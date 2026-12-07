"""Batch processing service: read one raw file, route every record, write the zones and a manifest.

No Lambda types here and no environment reads: the handler passes in the S3 client, config, rules and
logger, so every path is unit-testable with a fake S3. Error classification lives here:

  Data problem      -> NEVER raise. Route to quarantine/ (one record, or the whole file) and carry on.
  Transient AWS     -> raise RecoverableError. Lambda retries the async event twice, then the DLQ holds it.
  Anything unknown  -> let it propagate (AccessDenied, a bug). Same retry + DLQ path, for a human to read.
"""
import csv
import hashlib
import io
import json
from collections import Counter, defaultdict
from dataclasses import dataclass

from botocore.exceptions import ClientError

from validator import FileNameError, business_date, classify, load_ref, load_rules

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


def _code(e):
    return e.response.get("Error", {}).get("Code", "")


def _raise_classified(e):
    status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    if _code(e) in TRANSIENT_CODES or status >= 500:
        raise RecoverableError(_code(e) or str(status)) from e
    raise e


def _put(s3, bucket, key, body, cid, sha, content_type):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type,
                      Metadata={"correlation-id": cid, "source-sha256": sha})
    except ClientError as e:
        _raise_classified(e)


def _previous_manifest(s3, bucket, key):
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            return None
        _raise_classified(e)


def _csv_bytes(header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def process_object(s3, cfg, ruleset, bucket, key, cid, logger):
    """Process raw/<name>. Returns {"status": processed | already_processed | quarantined | ignored | missing, ...}."""
    name = key.rsplit("/", 1)[-1]
    if not key.startswith(cfg.raw_prefix):
        logger.warning("file.ignored", extra={"boundary": "internal", "key": key})
        return {"status": "ignored"}

    try:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            logger.warning("file.missing", extra={"boundary": "lambda->s3", "key": key, "error_type": "NoSuchKey"})
            return {"status": "missing"}
        _raise_classified(e)
    sha = hashlib.sha256(body).hexdigest()

    try:
        day, file_problem = business_date(name).isoformat(), None
    except FileNameError:
        day, file_problem = "unknown", "filename"
    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"

    prev = _previous_manifest(s3, bucket, manifest_key)
    if prev and (prev.get("source_sha256"), prev.get("rules_sha256"), prev.get("ref_data_sha256")) == \
            (sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"boundary": "internal", "key": manifest_key})
        return {"status": "already_processed", "manifest": prev}

    header, records, text_rows = [], [], []
    try:
        text = body.decode("utf-8")
        reader = csv.DictReader(io.StringIO(text, newline=""))
        header = reader.fieldnames or []
        records = list(reader)
        text_rows = list(csv.reader(io.StringIO(text, newline="")))[1:]
        if not header:
            file_problem = "empty"
    except (UnicodeDecodeError, csv.Error):
        header, records, text_rows, file_problem = [], [], [], "unreadable"

    manifest = {"source_key": key, "source_sha256": sha, "business_date": day, "correlation_id": cid,
                "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
                "rows_in": len(records)}

    if file_problem:
        file_res, results = {"route": "quarantine", "reason": file_problem, "rule": file_problem}, []
    else:
        file_res, results = classify(business_date(name), header, records,
                                     ruleset.file_rules, ruleset.rules, ruleset.ref)

    if file_res["route"] == "quarantine":
        reason = file_res["reason"]
        folder = f"{cfg.quarantine_prefix}{reason}/business_date={day}/"
        if file_problem:          # can't trust the bytes as CSV: keep them exactly as received
            _put(s3, bucket, folder + name, body, cid, sha, "application/octet-stream")
        else:
            _put(s3, bucket, folder + name, _csv_bytes(header + ["source_line"],
                 [r + [i + 2] for i, r in enumerate(text_rows)]), cid, sha, "text/csv")
        side = {"source_key": key, "correlation_id": cid, "reason": reason,
                "records": [{"file_rule": file_res["rule"]}]}
        _put(s3, bucket, folder + name + ".sidecar.json", json.dumps(side, indent=1).encode(), cid, sha, "application/json")
        manifest.update(file_route="quarantine", validated=0, flagged=0, duplicates=0,
                        quarantined={reason: len(records)}, balanced=True)
        logger.warning("file.quarantined", extra={"boundary": "lambda->s3", "key": folder + name,
                                                  "record_count": len(records)})
        _put(s3, bucket, manifest_key, json.dumps(manifest, indent=1).encode(), cid, sha, "application/json")
        return {"status": "quarantined", "manifest": manifest}

    by_zone = defaultdict(list)
    for r in results:
        if r["route"] in ("validated", "flagged"):
            by_zone[("validated", "")].append(r)
        elif r["route"] == "quarantine":
            by_zone[("quarantine", r["reason"])].append(r)
    for (zone, reason), items in by_zone.items():
        if zone == "validated":
            k = f"{cfg.validated_prefix}business_date={day}/{name}"
            data = _csv_bytes(header + ["flags", "source_line"],
                              [text_rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in items])
        else:
            k = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
            data = _csv_bytes(header + ["source_line"], [text_rows[r["line"] - 2] + [r["line"]] for r in items])
            side = {"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}
            _put(s3, bucket, k + ".sidecar.json", json.dumps(side, indent=1).encode(), cid, sha, "application/json")
        _put(s3, bucket, k, data, cid, sha, "text/csv")
        logger.info("zone.written", extra={"boundary": "lambda->s3", "key": k, "record_count": len(items)})

    counts = Counter(r["route"] for r in results)
    manifest.update(file_route="accepted", validated=counts["validated"], flagged=counts["flagged"],
                    duplicates=counts["duplicate"],
                    quarantined=dict(Counter(r["reason"] for r in results if r["route"] == "quarantine")))
    total = counts["validated"] + counts["flagged"] + counts["duplicate"] + counts["skipped"] + \
        sum(manifest["quarantined"].values())
    manifest["balanced"] = total == len(records)
    _put(s3, bucket, manifest_key, json.dumps(manifest, indent=1).encode(), cid, sha, "application/json")
    logger.info("file.processed", extra={"boundary": "lambda->s3", "key": manifest_key, "record_count": len(records)})
    if not manifest["balanced"]:
        logger.error("manifest.unbalanced", extra={"boundary": "internal", "error_type": "ManifestUnbalanced"})
    return {"status": "processed", "manifest": manifest}
