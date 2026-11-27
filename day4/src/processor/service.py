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
from datetime import date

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
        logger.warning("file.ignored", extra={"key": key})
        return {"status": "ignored"}

    try:
        raw = _call(s3.get_object, Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _is_missing(e):
            logger.warning("file.missing", extra={"key": key, "error_type": "NoSuchKey"})
            return {"status": "missing"}
        raise

    name = key.rsplit("/", 1)[-1]
    source_sha = hashlib.sha256(raw).hexdigest()
    try:
        day = business_date(name).isoformat()
    except FileNameError:
        day = "unknown"
    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"

    stored = _read_manifest(s3, bucket, manifest_key)
    if stored and (stored.get("source_sha256"), stored.get("rules_sha256"), stored.get("ref_data_sha256")) == (
            source_sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"key": key})
        return {"status": "already_processed", "manifest": stored}

    meta = {"correlation-id": cid, "source-sha256": source_sha}

    def put(out_key, body, content_type):
        _call(s3.put_object, Bucket=bucket, Key=out_key, Body=body, ContentType=content_type, Metadata=meta)

    def quarantine_path(reason):
        return f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"

    # ---- parse; every problem here is a whole-file data problem, never an exception
    text, header, rows, records = None, [], [], []
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if text is not None:
        rows = list(csv.reader(io.StringIO(text, newline="")))
        header, rows = (rows[0], rows[1:]) if rows else ([], [])
        records = list(csv.DictReader(io.StringIO(text, newline="")))

    file_res, results = None, []
    if day == "unknown":
        file_res = {"route": "quarantine", "reason": "filename", "rule": "filename"}
    elif text is None:
        file_res = {"route": "quarantine", "reason": "unreadable", "rule": "unreadable"}
    elif not header:
        file_res = {"route": "quarantine", "reason": "empty", "rule": "empty"}
    else:
        file_res, results = classify(date.fromisoformat(day), header, records,
                                     ruleset.file_rules, ruleset.rules, ruleset.ref)

    rows_in = len(rows)
    base = {"source_key": key, "source_sha256": source_sha, "business_date": day, "correlation_id": cid,
            "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256, "rows_in": rows_in}

    if file_res["route"] == "quarantine":
        reason = file_res["reason"]
        qkey = quarantine_path(reason)
        if reason in ("unreadable", "filename") or not header:
            body = raw                                          # keep the bytes exactly as received
        else:
            body = _csv_bytes([header + ["source_line"]] + [row + [i + 2] for i, row in enumerate(rows)])
        put(qkey, body, "text/csv")
        put(qkey + ".sidecar.json",
            _sidecar(key, cid, reason, [{"file_rule": file_res.get("rule") or reason}]), "application/json")
        manifest = dict(base, file_route="quarantine", validated=0, flagged=0, duplicates=0,
                        quarantined={reason: rows_in}, balanced=True)
        put(manifest_key, json.dumps(manifest, indent=1).encode(), "application/json")
        logger.warning("file.quarantined", extra={"key": key, "record_count": rows_in, "error_type": reason})
        return {"status": "quarantined", "manifest": manifest}

    # ---- accepted: route each record (same grouping and order as Day 3's write_zones)
    zones = defaultdict(list)
    for r in results:
        if r["route"] in ("validated", "flagged"):
            zones[("validated", "")].append(r)
        elif r["route"] == "quarantine":
            zones[("quarantine", r["reason"])].append(r)

    for (zone, reason), items in zones.items():
        if zone == "validated":
            zkey = f"{cfg.validated_prefix}business_date={day}/{name}"
            put(zkey, _csv_bytes([header + ["flags", "source_line"]]
                                 + [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in items]), "text/csv")
        else:
            zkey = quarantine_path(reason)
            put(zkey, _csv_bytes([header + ["source_line"]] + [rows[r["line"] - 2] + [r["line"]] for r in items]),
                "text/csv")
            put(zkey + ".sidecar.json",
                _sidecar(key, cid, reason, [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]),
                "application/json")
        logger.info("zone.written", extra={"key": zkey, "record_count": len(items), "boundary": "lambda->s3"})

    counts = Counter(r["route"] for r in results)
    quarantined = dict(Counter(r["reason"] for r in results if r["route"] == "quarantine"))
    total_out = (counts["validated"] + counts["flagged"] + counts["duplicate"]
                 + sum(quarantined.values()) + counts["skipped"])
    manifest = dict(base, file_route="accepted", validated=counts["validated"], flagged=counts["flagged"],
                    duplicates=counts["duplicate"], quarantined=quarantined, balanced=total_out == rows_in)
    put(manifest_key, json.dumps(manifest, indent=1).encode(), "application/json")   # LAST: marks the file done
    logger.info("file.processed", extra={"key": key, "record_count": rows_in})
    return {"status": "processed", "manifest": manifest}


def _call(fn, **kwargs):
    """Call S3; turn transient ClientErrors into RecoverableError, re-raise the rest unchanged."""
    try:
        return fn(**kwargs)
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0
        if code in TRANSIENT_CODES or status >= 500:
            raise RecoverableError(code or str(status)) from e
        raise


def _is_missing(e):
    return (e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404")
            or e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404)


def _read_manifest(s3, bucket, key):
    try:
        body = _call(s3.get_object, Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _is_missing(e):
            return None
        raise
    try:
        return json.loads(body)
    except ValueError:
        return None          # a corrupt manifest means "not done": reprocess and overwrite it


def _csv_bytes(rows):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(rows)
    return buf.getvalue().encode("utf-8")


def _sidecar(key, cid, reason, records):
    return json.dumps({"source_key": key, "correlation_id": cid, "reason": reason, "records": records},
                      indent=1).encode("utf-8")
