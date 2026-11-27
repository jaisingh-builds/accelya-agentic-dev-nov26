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
        logger.warning("file.ignored", extra={"key": key})
        return {"status": "ignored"}
    raw = _get(s3, bucket, key)
    if raw is None:
        logger.warning("file.missing", extra={"boundary": "lambda->s3", "key": key, "error_type": "NoSuchKey"})
        return {"status": "missing"}

    name = key.rsplit("/", 1)[-1]
    try:
        file_date = business_date(name)
    except FileNameError:
        file_date = None
    day = file_date.isoformat() if file_date else "unknown"
    src_sha = hashlib.sha256(raw).hexdigest()
    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"
    stored = _stored_manifest(s3, bucket, manifest_key)
    if stored and (stored.get("source_sha256"), stored.get("rules_sha256"), stored.get("ref_data_sha256")) == (
            src_sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"key": key})
        return {"status": "already_processed", "manifest": stored}

    meta = {"correlation-id": cid, "source-sha256": src_sha}
    parsed = _parse(raw)
    header, records, rows = parsed or ([], [], [])
    if file_date is None:
        file_res, results = {"route": "quarantine", "reason": "filename"}, []
    elif parsed is None:
        file_res, results = {"route": "quarantine", "reason": "unreadable"}, []
    elif not header:
        file_res, results = {"route": "quarantine", "reason": "empty"}, []
    else:
        file_res, results = classify(file_date, header, records, ruleset.file_rules, ruleset.rules, ruleset.ref)

    manifest = {"source_key": key, "source_sha256": src_sha, "business_date": day, "correlation_id": cid,
                "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
                "rows_in": len(records), "file_route": file_res["route"]}

    if file_res["route"] == "quarantine":
        reason = file_res["reason"]
        zone_key = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
        body = raw if reason in RAW_BYTES_REASONS else _csv(header + ["source_line"], [r + [i + 2] for i, r in enumerate(rows)])
        _put(s3, bucket, zone_key, body, "text/csv", meta)
        _put(s3, bucket, zone_key + ".sidecar.json",
             _json({"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"file_rule": file_res.get("rule") or reason}]}), "application/json", meta)
        logger.info("zone.written", extra={"boundary": "lambda->s3", "key": zone_key, "record_count": len(records)})
        manifest.update(validated=0, flagged=0, duplicates=0, quarantined={reason: len(records)}, balanced=True)
        _put(s3, bucket, manifest_key, _json(manifest), "application/json", meta)
        logger.warning("file.quarantined", extra={"key": key, "record_count": len(records), "error_type": reason})
        return {"status": "quarantined", "manifest": manifest}

    validated = [r for r in results if r["route"] in ("validated", "flagged")]
    quarantined = defaultdict(list)
    for r in results:
        if r["route"] == "quarantine":
            quarantined[r["reason"]].append(r)
    if validated:
        zone_key = f"{cfg.validated_prefix}business_date={day}/{name}"
        _put(s3, bucket, zone_key, _csv(header + ["flags", "source_line"],
                                        [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in validated]),
             "text/csv", meta)
        logger.info("zone.written", extra={"boundary": "lambda->s3", "key": zone_key, "record_count": len(validated)})
    for reason, items in quarantined.items():
        zone_key = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
        _put(s3, bucket, zone_key, _csv(header + ["source_line"], [rows[r["line"] - 2] + [r["line"]] for r in items]),
             "text/csv", meta)
        _put(s3, bucket, zone_key + ".sidecar.json",
             _json({"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}), "application/json", meta)
        logger.info("zone.written", extra={"boundary": "lambda->s3", "key": zone_key, "record_count": len(items)})

    counts = Counter(r["route"] for r in results)
    manifest.update(validated=counts["validated"], flagged=counts["flagged"], duplicates=counts["duplicate"],
                    quarantined={k: len(v) for k, v in quarantined.items()})
    manifest["balanced"] = (counts["validated"] + counts["flagged"] + counts["duplicate"] + counts["skipped"]
                            + sum(manifest["quarantined"].values())) == len(records)
    _put(s3, bucket, manifest_key, _json(manifest), "application/json", meta)
    logger.info("file.processed", extra={"key": key, "record_count": len(records)})
    return {"status": "processed", "manifest": manifest}


RAW_BYTES_REASONS = {"filename", "unreadable", "empty"}   # can't be re-written as CSV rows: keep the original bytes


def _parse(raw):
    """(header, records as dicts for the rules, rows as lists for the zones), or None if not UTF-8 CSV.
    Same two readers as Day 3's classify.py, so line numbers and bytes match."""
    try:
        text = raw.decode("utf-8")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        records = list(reader)
        header = list(reader.fieldnames or [])
        rows = list(csv.reader(io.StringIO(text, newline="")))[1:]
    except (UnicodeDecodeError, csv.Error):
        return None
    return header, records, rows


def _csv(header, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def _json(obj):
    return json.dumps(obj, indent=1).encode("utf-8")


def _error(e):
    err = e.response.get("Error", {})
    return err.get("Code", ""), e.response.get("ResponseMetadata", {}).get("HTTPStatusCode") or 0


def _raise(e):
    """Transient -> RecoverableError carrying only the AWS error code (never the message); anything else unchanged."""
    code, status = _error(e)
    if code in TRANSIENT_CODES or status >= 500:
        raise RecoverableError(code or f"HTTP{status}") from e
    raise e


def _get(s3, bucket, key):
    """The object's bytes, or None if it does not exist."""
    try:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        code, status = _error(e)
        if code in ("NoSuchKey", "404") or status == 404:
            return None
        _raise(e)


def _stored_manifest(s3, bucket, key):
    raw = _get(s3, bucket, key)
    if raw is None:
        return None
    try:
        m = json.loads(raw)
    except ValueError:
        return None   # a corrupt manifest means "not done": reprocess and overwrite it
    return m if isinstance(m, dict) else None


def _put(s3, bucket, key, body, content_type, meta):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type, Metadata=meta)
    except ClientError as e:
        _raise(e)
