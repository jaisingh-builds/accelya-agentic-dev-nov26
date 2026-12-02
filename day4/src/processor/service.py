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
from collections import Counter, defaultdict
from dataclasses import dataclass

from botocore.exceptions import ClientError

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


def _raise_if_transient(e):
    code = e.response["Error"]["Code"]
    status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
    if code in TRANSIENT_CODES or status >= 500:
        raise RecoverableError(str(e)) from e


def _put(s3, bucket, key, body, content_type, metadata):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type, Metadata=metadata)
    except ClientError as e:
        _raise_if_transient(e)
        raise


def _csv_bytes(header, data_rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(data_rows)
    return buf.getvalue().encode("utf-8")


def _build_manifest(source_key, source_sha, day, cid, ruleset, file_route,
                    rows_in, validated, flagged, duplicates, quarantined):
    m = {
        "source_key": source_key, "source_sha256": source_sha,
        "business_date": day, "correlation_id": cid,
        "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
        "rows_in": rows_in, "file_route": file_route,
        "validated": validated, "flagged": flagged, "duplicates": duplicates,
        "quarantined": quarantined,
    }
    total = validated + flagged + duplicates + sum(quarantined.values())
    m["balanced"] = total == rows_in
    return m


def _quarantine_whole(s3, cfg, bucket, key, name, day, body, rows_in,
                      reason, file_rule, cid, source_sha, meta, ruleset,
                      manifest_key, logger):
    prefix = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
    _put(s3, bucket, prefix, body, "application/octet-stream", meta)
    side = {"source_key": key, "correlation_id": cid, "reason": reason,
            "records": [{"file_rule": file_rule}]}
    _put(s3, bucket, prefix + ".sidecar.json",
         json.dumps(side, indent=1).encode(), "application/json", meta)
    manifest = _build_manifest(key, source_sha, day, cid, ruleset, "quarantine",
                               rows_in, 0, 0, 0, {reason: rows_in})
    logger.warning("file.quarantined", extra={
        "boundary": "internal", "key": key, "record_count": rows_in})
    _put(s3, bucket, manifest_key,
         json.dumps(manifest, indent=1).encode(), "application/json", meta)
    return {"status": "quarantined", "manifest": manifest}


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
    name = key.rsplit("/", 1)[-1]

    if not key.startswith(cfg.raw_prefix):
        logger.warning("file.ignored", extra={"boundary": "internal", "key": key})
        return {"status": "ignored"}

    try:
        file_date = business_date(name)
        day = file_date.isoformat()
    except FileNameError:
        file_date = None
        day = "unknown"

    try:
        raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        code = e.response["Error"]["Code"]
        status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if code == "NoSuchKey" or status == 404:
            logger.warning("file.missing", extra={
                "boundary": "s3->lambda", "key": key, "error_type": "NoSuchKey"})
            return {"status": "missing"}
        _raise_if_transient(e)
        raise

    source_sha = hashlib.sha256(raw).hexdigest()
    meta = {"correlation-id": cid, "source-sha256": source_sha}
    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"

    try:
        prev = json.loads(s3.get_object(Bucket=bucket, Key=manifest_key)["Body"].read())
        if (prev.get("source_sha256") == source_sha
                and prev.get("rules_sha256") == ruleset.rules_sha256
                and prev.get("ref_data_sha256") == ruleset.ref_data_sha256):
            logger.info("file.already_processed", extra={
                "boundary": "internal", "key": key})
            return {"status": "already_processed"}
    except ClientError:
        pass

    if file_date is None:
        return _quarantine_whole(s3, cfg, bucket, key, name, day, raw, 0,
                                 "filename", "filename", cid, source_sha, meta,
                                 ruleset, manifest_key, logger)

    try:
        text = raw.decode("utf-8")
    except (UnicodeDecodeError, ValueError):
        return _quarantine_whole(s3, cfg, bucket, key, name, day, raw, 0,
                                 "unreadable", "unreadable", cid, source_sha, meta,
                                 ruleset, manifest_key, logger)

    reader = csv.reader(io.StringIO(text))
    try:
        header = next(reader)
    except StopIteration:
        return _quarantine_whole(s3, cfg, bucket, key, name, day, b"", 0,
                                 "empty", "empty", cid, source_sha, meta,
                                 ruleset, manifest_key, logger)
    rows = list(reader)
    dict_rows = [dict(zip(header, row)) for row in rows]

    file_res, results = classify(file_date, header, dict_rows,
                                 ruleset.file_rules, ruleset.rules, ruleset.ref)

    if file_res["route"] == "quarantine":
        reason = file_res["reason"]
        csv_body = _csv_bytes(header + ["source_line"],
                              [rows[i] + [i + 2] for i in range(len(rows))])
        prefix = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
        _put(s3, bucket, prefix, csv_body, "text/csv", meta)
        side = {"source_key": key, "correlation_id": cid, "reason": reason,
                "records": [{"file_rule": file_res["rule"]}]}
        _put(s3, bucket, prefix + ".sidecar.json",
             json.dumps(side, indent=1).encode(), "application/json", meta)
        manifest = _build_manifest(key, source_sha, day, cid, ruleset, "quarantine",
                                   len(rows), 0, 0, 0, {reason: len(rows)})
        logger.warning("file.quarantined", extra={
            "boundary": "internal", "key": key, "record_count": len(rows)})
        _put(s3, bucket, manifest_key,
             json.dumps(manifest, indent=1).encode(), "application/json", meta)
        return {"status": "quarantined", "manifest": manifest}

    validated_rows = []
    quarantine_by_reason = defaultdict(list)
    counts = Counter()

    for r in results:
        counts[r["route"]] += 1
        if r["route"] in ("validated", "flagged"):
            validated_rows.append(r)
        elif r["route"] == "quarantine":
            quarantine_by_reason[r["reason"]].append(r)

    if validated_rows:
        body = _csv_bytes(header + ["flags", "source_line"],
                          [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]]
                           for r in validated_rows])
        vkey = f"{cfg.validated_prefix}business_date={day}/{name}"
        _put(s3, bucket, vkey, body, "text/csv", meta)
        logger.info("zone.written", extra={
            "boundary": "lambda->s3", "key": vkey,
            "record_count": len(validated_rows)})

    for reason, items in sorted(quarantine_by_reason.items()):
        body = _csv_bytes(header + ["source_line"],
                          [rows[r["line"] - 2] + [r["line"]] for r in items])
        qkey = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
        _put(s3, bucket, qkey, body, "text/csv", meta)
        side = {"source_key": key, "correlation_id": cid, "reason": reason,
                "records": [{"source_line": r["line"], "rule_id": r["rule"]}
                            for r in items]}
        _put(s3, bucket, qkey + ".sidecar.json",
             json.dumps(side, indent=1).encode(), "application/json", meta)
        logger.info("zone.written", extra={
            "boundary": "lambda->s3", "key": qkey, "record_count": len(items)})

    q_counts = {reason: len(items)
                for reason, items in quarantine_by_reason.items()}
    manifest = _build_manifest(key, source_sha, day, cid, ruleset, "accepted",
                               len(rows), counts["validated"], counts["flagged"],
                               counts["duplicate"], q_counts)

    if not manifest["balanced"]:
        logger.error("manifest.unbalanced", extra={
            "boundary": "internal", "key": key,
            "record_count": len(rows), "error_type": "UnbalancedManifest"})

    _put(s3, bucket, manifest_key,
         json.dumps(manifest, indent=1).encode(), "application/json", meta)
    logger.info("file.processed", extra={
        "boundary": "lambda->s3", "key": key, "record_count": len(rows)})

    return {"status": "processed", "manifest": manifest}
