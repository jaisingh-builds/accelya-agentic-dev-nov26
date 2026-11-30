"""Batch processing service: read one raw file, route every record, write the zones and a manifest.

No Lambda types here and no environment reads: the handler passes in the S3 client, config, rules and
logger, so every path is unit-testable with a fake S3. Error classification lives here:

  Data problem      -> NEVER raise. Route to quarantine/ (one record, or the whole file) and carry on.
  Transient AWS     -> raise RecoverableError. Lambda retries the async event twice, then the DLQ holds it.
  Anything unknown  -> let it propagate (AccessDenied, a bug). Same retry + DLQ path, for a human to read.

LAB 2: implement process_object() below with your AI assistant (prompt: day4/prompts/m4-processor-prompt.md).
Done when: python3 day4/tests/run_tests.py shows unit 13/13.
"""
import csv
import hashlib
import io
import json
import os
from collections import Counter, defaultdict
from dataclasses import dataclass

from botocore.exceptions import ClientError

from validator import FileNameError, business_date, classify, load_ref, load_rules

TRANSIENT_CODES = {"SlowDown", "InternalError", "ServiceUnavailable", "RequestTimeout",
                   "Throttling", "ThrottlingException", "RequestLimitExceeded"}


class RecoverableError(Exception):
    """A retry may succeed (throttling, 5xx). Carries the originating AWS code."""

    def __init__(self, message="", code=None):
        super().__init__(message)
        self.code = code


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


# ---------------------------------------------------------------- AWS error helpers
def _aws_error(e):
    code = e.response.get("Error", {}).get("Code", "")
    status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    return code, status


def _reraise(e):
    """Transient -> RecoverableError; anything else -> propagate unchanged."""
    code, status = _aws_error(e)
    if code in TRANSIENT_CODES or (isinstance(status, int) and status >= 500):
        raise RecoverableError(code or "transient", code=code) from e
    raise e


def _put(s3, bucket, key, body, cid, source_sha):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body,
                      Metadata={"correlation-id": cid, "source-sha256": source_sha})
    except ClientError as e:
        _reraise(e)


def _read_manifest(s3, bucket, key):
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read().decode("utf-8"))
    except ClientError as e:
        code, status = _aws_error(e)
        if code in ("NoSuchKey", "404") or status == 404:
            return None
        _reraise(e)
    except (ValueError, UnicodeDecodeError):
        return None


def _json_text(obj):
    """Same bytes as Path(...).write_text(json.dumps(obj, indent=1)) on this platform:
    write_text runs in text mode, so it writes os.linesep ('\\r\\n' on Windows, '\\n' on Linux/Lambda)."""
    return json.dumps(obj, indent=1).replace("\n", os.linesep)


def _count_rows(raw):
    try:
        return max(len(list(csv.reader(io.StringIO(raw.decode("utf-8"))))) - 1, 0)
    except (UnicodeDecodeError, csv.Error):
        return 0


def _manifest(cfg, name, day, cid, source_sha, ruleset, rows_in, file_route,
              validated, flagged, duplicates, quarantined, skipped):
    m = {"source_key": f"{cfg.raw_prefix}{name}", "source_sha256": source_sha, "business_date": day,
         "correlation_id": cid, "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
         "rows_in": rows_in, "file_route": file_route, "validated": validated, "flagged": flagged,
         "duplicates": duplicates, "quarantined": quarantined}
    m["balanced"] = (validated + flagged + duplicates + sum(quarantined.values()) + skipped) == rows_in
    return m


def _put_manifest(s3, cfg, bucket, name, day, manifest, cid, source_sha):
    _put(s3, bucket, f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json",
         _json_text(manifest), cid, source_sha)


def _quarantine_whole(s3, cfg, bucket, name, day, reason, rule, raw, rows_in,
                      cid, source_sha, ruleset, logger):
    """Reject the whole file: keep the raw bytes, write a sidecar and a manifest, never raise."""
    qkey = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
    _put(s3, bucket, qkey, raw, cid, source_sha)
    side = {"source_key": f"{cfg.raw_prefix}{name}", "correlation_id": cid, "reason": reason,
            "records": [{"file_rule": rule or reason}]}
    _put(s3, bucket, qkey + ".sidecar.json", _json_text(side), cid, source_sha)
    manifest = _manifest(cfg, name, day, cid, source_sha, ruleset, rows_in, "quarantine",
                         0, 0, 0, {reason: rows_in}, 0)
    _put_manifest(s3, cfg, bucket, name, day, manifest, cid, source_sha)
    logger.warning("file.quarantined", extra={"key": qkey, "record_count": rows_in})
    return {"status": "quarantined", "manifest": manifest}


def process_object(s3, cfg, ruleset, bucket, key, cid, logger):
    """Process one raw object. Returns a dict with "status" and, when a manifest exists, "manifest".

    status  ignored            key does not start with cfg.raw_prefix       -> WARNING file.ignored, write nothing
            missing            get_object says NoSuchKey / 404              -> WARNING file.missing (error_type NoSuchKey)
            already_processed  manifest exists with the same source_sha256,
                               rules_sha256 and ref_data_sha256              -> INFO file.already_processed, write nothing
            quarantined        whole file rejected                          -> WARNING file.quarantined
            processed          records routed                               -> INFO zone.written per zone, INFO file.processed
    """
    name = key.rsplit("/", 1)[-1]
    if not key.startswith(cfg.raw_prefix):
        logger.warning("file.ignored", extra={"key": key})
        return {"status": "ignored"}

    try:
        raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        code, status = _aws_error(e)
        if code in ("NoSuchKey", "404") or status == 404:
            logger.warning("file.missing", extra={"key": key, "error_type": "NoSuchKey"})
            return {"status": "missing"}
        _reraise(e)

    source_sha = hashlib.sha256(raw).hexdigest()
    try:
        bd = business_date(name)
        day = bd.isoformat()
    except FileNameError:
        bd, day = None, "unknown"

    existing = _read_manifest(s3, bucket, f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json")
    if (existing and existing.get("source_sha256") == source_sha
            and existing.get("rules_sha256") == ruleset.rules_sha256
            and existing.get("ref_data_sha256") == ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"key": key})
        return {"status": "already_processed", "manifest": existing}

    if bd is None:
        return _quarantine_whole(s3, cfg, bucket, name, day, "filename", None, raw,
                                 _count_rows(raw), cid, source_sha, ruleset, logger)
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return _quarantine_whole(s3, cfg, bucket, name, day, "unreadable", None, raw,
                                 0, cid, source_sha, ruleset, logger)
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or not rows[0]:
        return _quarantine_whole(s3, cfg, bucket, name, day, "empty", None, raw,
                                 0, cid, source_sha, ruleset, logger)

    header, data_rows = rows[0], rows[1:]
    dict_rows = [dict(zip(header, r)) for r in data_rows]
    file_res, results = classify(bd, header, dict_rows, ruleset.file_rules, ruleset.rules, ruleset.ref)
    if file_res["route"] == "quarantine":
        return _quarantine_whole(s3, cfg, bucket, name, day, file_res["reason"], file_res.get("rule"),
                                 raw, len(data_rows), cid, source_sha, ruleset, logger)

    by_zone = defaultdict(list)
    for r in results:
        if r["route"] in ("validated", "flagged"):
            by_zone[("validated", "")].append(r)
        elif r["route"] == "quarantine":
            by_zone[("quarantine", r["reason"])].append(r)

    for (zone, reason), items in by_zone.items():
        buf = io.StringIO()
        w = csv.writer(buf)
        if zone == "validated":
            zkey = f"{cfg.validated_prefix}business_date={day}/{name}"
            w.writerow(header + ["flags", "source_line"])
            for r in items:
                w.writerow(data_rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]])
            _put(s3, bucket, zkey, buf.getvalue(), cid, source_sha)
        else:
            zkey = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
            w.writerow(header + ["source_line"])
            for r in items:
                w.writerow(data_rows[r["line"] - 2] + [r["line"]])
            _put(s3, bucket, zkey, buf.getvalue(), cid, source_sha)
            side = {"source_key": f"{cfg.raw_prefix}{name}", "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}
            _put(s3, bucket, zkey + ".sidecar.json", _json_text(side), cid, source_sha)
        logger.info("zone.written", extra={"key": zkey, "record_count": len(items)})

    counts = Counter(r["route"] for r in results)
    quarantined = dict(Counter(r["reason"] for r in results if r["route"] == "quarantine"))
    manifest = _manifest(cfg, name, day, cid, source_sha, ruleset, len(data_rows), "accepted",
                         counts["validated"], counts["flagged"], counts["duplicate"], quarantined,
                         counts["skipped"])
    _put_manifest(s3, cfg, bucket, name, day, manifest, cid, source_sha)
    logger.info("file.processed", extra={"key": key, "record_count": len(data_rows)})
    return {"status": "processed", "manifest": manifest}
