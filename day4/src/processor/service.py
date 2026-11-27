"""Batch processing service: read one raw file, route every record, write the zones and a manifest.

No Lambda types here and no environment reads: the handler passes in the S3 client, config, rules and
logger, so every path is unit-testable with a fake S3. Error classification lives here:

  Data problem      -> NEVER raise. Route to quarantine/ (one record, or the whole file) and carry on.
  Transient AWS     -> raise RecoverableError. Lambda retries the async event twice, then the DLQ holds it.
  Anything unknown  -> let it propagate (AccessDenied, a bug). Same retry + DLQ path, for a human to read.

LAB 2: implement process_object() below with your AI assistant (prompt: day4/prompts/m4-processor-prompt.md).
Done when: python3 day4/tests/run_tests.py shows unit 13/13.
"""
import csv           # noqa: F401  (you will need these)
import hashlib       # noqa: F401
import io            # noqa: F401
import json          # noqa: F401
from collections import Counter, defaultdict   # noqa: F401
from dataclasses import dataclass

from botocore.exceptions import ClientError    # noqa: F401

from validator import FileNameError, business_date, classify, load_ref, load_rules   # noqa: F401

TRANSIENT_CODES = {"SlowDown", "InternalError", "ServiceUnavailable", "RequestTimeout",
                   "Throttling", "ThrottlingException", "RequestLimitExceeded"}


class RecoverableError(Exception):
    """A retry may succeed (throttling, 5xx)."""


@dataclass(frozen=True)
class Ruleset:
    file_rules: list
    rules: list
    rules_sha256: str
    ref: dict
    ref_data_sha256: str


def load_ruleset(cfg):
    file_rules, rules, rules_sha = load_rules(cfg.rules_path)
    ref, ref_sha = load_ref(cfg.ref_dir)
    return Ruleset(file_rules, rules, rules_sha, ref, ref_sha)


def process_object(s3, cfg, ruleset, bucket, key, cid, logger):
    """Process one raw object. Returns a dict with "status" and, when a manifest exists, "manifest".

    status  ignored            key does not start with cfg.raw_prefix       -> WARNING file.ignored, write nothing
            missing            get_object says NoSuchKey / 404              -> WARNING file.missing (error_type NoSuchKey)
            already_processed  manifest exists with the same source_sha256,
                               rules_sha256 and ref_data_sha256              -> INFO file.already_processed, write nothing
            quarantined        whole file rejected                          -> WARNING file.quarantined
            processed          records routed                               -> INFO zone.written per zone, INFO file.processed

    name = last part of key; day = validator.business_date(name).isoformat(), or "unknown" if FileNameError.
    Whole-file reasons: "filename" (no date in the name), "unreadable" (not UTF-8), "empty" (no header),
    or the header file rule from the rules file ("schema").

    Layout (same as Day 3's classify.py --zones, so the bytes match):
      validated/business_date=<day>/<name>                 header + flags + source_line; validated AND flagged rows
      quarantine/<reason>/business_date=<day>/<name>       header + source_line
      quarantine/<reason>/business_date=<day>/<name>.sidecar.json
            {"source_key", "correlation_id", "reason", "records": [{"source_line", "rule_id"}]}   (json indent=1)
            whole-file quarantine: "records": [{"file_rule": <rule or reason>}]; unreadable/filename keep the raw bytes
      manifests/business_date=<day>/<name>.manifest.json   written LAST (it marks the file as done)
            source_key, source_sha256, business_date, correlation_id, rules_sha256, ref_data_sha256, rows_in,
            file_route, validated, flagged, duplicates, quarantined {reason: count}, balanced

    Every put_object carries Metadata {"correlation-id": cid, "source-sha256": <sha256 of the raw bytes>}.
    Errors: ClientError with a code in TRANSIENT_CODES or HTTP status >= 500 -> raise RecoverableError;
            any other ClientError -> re-raise it unchanged. Data problems never raise.
    Logging: identifiers and counts only (key, record_count, error_type). Never a row or a field value.
    """
    if not key.startswith(cfg.raw_prefix):
        logger.warning("file.ignored", extra={"boundary": "s3->lambda", "bucket": bucket, "key": key})
        return {"status": "ignored"}

    name = key.rsplit("/", 1)[-1]
    try:
        raw = _call(s3.get_object, Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            logger.warning("file.missing", extra={"boundary": "lambda->s3", "bucket": bucket, "key": key,
                                                  "error_type": "NoSuchKey"})
            return {"status": "missing"}
        raise
    source_sha = hashlib.sha256(raw).hexdigest()

    try:
        file_date = business_date(name)
        day = file_date.isoformat()
    except FileNameError:
        file_date, day = None, "unknown"

    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"
    stored = _stored_manifest(s3, bucket, manifest_key)
    if stored and (stored.get("source_sha256"), stored.get("rules_sha256"), stored.get("ref_data_sha256")) == (
            source_sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"boundary": "lambda->s3", "bucket": bucket, "key": key})
        return {"status": "already_processed", "manifest": stored}

    meta = {"correlation-id": cid, "source-sha256": source_sha}

    def put(k, body, content_type):
        _call(s3.put_object, Bucket=bucket, Key=k, Body=body, ContentType=content_type, Metadata=meta)

    def base_manifest(rows_in, file_route):
        return {"source_key": key, "source_sha256": source_sha, "business_date": day, "correlation_id": cid,
                "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
                "rows_in": rows_in, "file_route": file_route}

    def quarantine_file(reason, file_rule, header=None, rows=None):
        folder = f"{cfg.quarantine_prefix}{reason}/business_date={day}/"
        if header is None:                          # unreadable / filename: keep the raw bytes as received
            put(folder + name, raw, "text/csv")
        else:
            put(folder + name, _csv([header + ["source_line"]] + [r + [i + 2] for i, r in enumerate(rows)]), "text/csv")
        side = {"source_key": key, "correlation_id": cid, "reason": reason, "records": [{"file_rule": file_rule}]}
        put(folder + name + ".sidecar.json", json.dumps(side, indent=1).encode("utf-8"), "application/json")
        rows_in = len(rows or [])
        manifest = dict(base_manifest(rows_in, "quarantine"), validated=0, flagged=0, duplicates=0,
                        quarantined={reason: max(rows_in, 1)}, balanced=True)
        put(manifest_key, json.dumps(manifest, indent=1).encode("utf-8"), "application/json")
        logger.warning("file.quarantined", extra={"boundary": "lambda->s3", "bucket": bucket, "key": key,
                                                  "record_count": rows_in, "error_type": f"File_{reason}"})
        return {"status": "quarantined", "manifest": manifest}

    if file_date is None:
        return quarantine_file("filename", "filename")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return quarantine_file("unreadable", "unreadable")
    reader = csv.reader(io.StringIO(text, newline=""))
    header = next(reader, None)
    if not header:
        return quarantine_file("empty", "empty")
    rows = [r for r in reader if r]

    file_res, results = classify(file_date, header, [dict(zip(header, r)) for r in rows],
                                 ruleset.file_rules, ruleset.rules, ruleset.ref)
    if file_res["route"] == "quarantine":
        return quarantine_file(file_res["reason"], file_res["rule"], header, rows)

    by_zone = defaultdict(list)
    for r in results:
        if r["route"] in ("validated", "flagged"):
            by_zone[("validated", "")].append(r)
        elif r["route"] == "quarantine":
            by_zone[("quarantine", r["reason"])].append(r)
    for (zone, reason), items in by_zone.items():
        if zone == "validated":
            folder = f"{cfg.validated_prefix}business_date={day}/"
            body = _csv([header + ["flags", "source_line"]]
                        + [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in items])
        else:
            folder = f"{cfg.quarantine_prefix}{reason}/business_date={day}/"
            body = _csv([header + ["source_line"]] + [rows[r["line"] - 2] + [r["line"]] for r in items])
        put(folder + name, body, "text/csv")
        if zone == "quarantine":
            side = {"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}
            put(folder + name + ".sidecar.json", json.dumps(side, indent=1).encode("utf-8"), "application/json")
        logger.info("zone.written", extra={"boundary": "lambda->s3", "bucket": bucket, "key": folder + name,
                                           "record_count": len(items)})

    counts = Counter(r["route"] for r in results)
    quarantined = dict(Counter(r["reason"] for r in results if r["route"] == "quarantine"))
    total_out = counts["validated"] + counts["flagged"] + counts["duplicate"] + counts["skipped"] + sum(quarantined.values())
    manifest = dict(base_manifest(len(rows), "accepted"), validated=counts["validated"], flagged=counts["flagged"],
                    duplicates=counts["duplicate"], quarantined=quarantined, balanced=total_out == len(rows))
    put(manifest_key, json.dumps(manifest, indent=1).encode("utf-8"), "application/json")   # LAST: marks the file done
    logger.info("file.processed", extra={"boundary": "lambda->s3", "bucket": bucket, "key": key,
                                         "record_count": len(rows)})
    return {"status": "processed", "manifest": manifest}


def _code(e):
    return e.response.get("Error", {}).get("Code", "")


def _call(fn, **kwargs):
    """One S3 call. Transient failures become RecoverableError; every other ClientError is re-raised unchanged."""
    try:
        return fn(**kwargs)
    except ClientError as e:
        status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0
        if _code(e) in TRANSIENT_CODES or status >= 500:
            raise RecoverableError(_code(e) or str(status)) from e
        raise


def _stored_manifest(s3, bucket, key):
    """The manifest from an earlier run, or None if there is none (or it is unreadable: then reprocess)."""
    try:
        body = _call(s3.get_object, Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            return None
        raise
    try:
        return json.loads(body)
    except ValueError:
        return None


def _csv(rows):
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")
