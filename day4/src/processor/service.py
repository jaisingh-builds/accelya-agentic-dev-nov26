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
    """A retry may succeed (throttling, 5xx). .code is the AWS error code (safe to log; never the message)."""

    def __init__(self, code):
        super().__init__(code)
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
        logger.warning("file.ignored", extra={"boundary": "internal", "key": key})
        return {"status": "ignored"}

    name = key.rsplit("/", 1)[-1]
    try:
        raw = _s3(lambda: s3.get_object(Bucket=bucket, Key=key))["Body"].read()
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            logger.warning("file.missing", extra={"boundary": "lambda->s3", "key": key, "error_type": "NoSuchKey"})
            return {"status": "missing"}
        raise
    source_sha = hashlib.sha256(raw).hexdigest()

    try:
        day = business_date(name).isoformat()
    except FileNameError:
        day = "unknown"
    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"
    stored = _read_manifest(s3, bucket, manifest_key)
    if stored and (stored.get("source_sha256"), stored.get("rules_sha256"), stored.get("ref_data_sha256")) == (
            source_sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
        logger.info("file.already_processed", extra={"boundary": "lambda->s3", "key": key})
        return {"status": "already_processed", "manifest": stored}

    meta = {"correlation-id": cid, "source-sha256": source_sha}

    def put(k, body, ctype):
        _s3(lambda: s3.put_object(Bucket=bucket, Key=k, Body=body, ContentType=ctype, Metadata=meta))

    def manifest(rows_in, file_route, counts, quarantined):
        m = {"source_key": key, "source_sha256": source_sha, "business_date": day, "correlation_id": cid,
             "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
             "rows_in": rows_in, "file_route": file_route,
             "validated": counts["validated"], "flagged": counts["flagged"], "duplicates": counts["duplicate"],
             "quarantined": quarantined}
        out = m["validated"] + m["flagged"] + m["duplicates"] + sum(quarantined.values()) + counts["skipped"]
        m["balanced"] = out == rows_in
        put(manifest_key, json.dumps(m, indent=1).encode("utf-8"), "application/json")   # LAST: marks the file done
        return m

    def quarantine_file(reason, file_rule, header=None, rows=None):
        """Whole-file rejection. Parsed files keep Day 3's layout; unparseable ones keep the raw bytes."""
        base = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
        if header is None:
            put(base, raw, "application/octet-stream")
        else:
            put(base, _csv([header + ["source_line"]] + [r + [i + 2] for i, r in enumerate(rows)]), "text/csv")
        side = {"source_key": key, "correlation_id": cid, "reason": reason, "records": [{"file_rule": file_rule}]}
        put(base + ".sidecar.json", json.dumps(side, indent=1).encode("utf-8"), "application/json")
        n = len(rows or [])
        m = manifest(n, "quarantine", Counter(), {reason: n})
        logger.warning("file.quarantined", extra={"boundary": "lambda->s3", "key": key, "error_code": reason,
                                                  "record_count": n})
        return {"status": "quarantined", "manifest": m}

    if day == "unknown":
        return quarantine_file("filename", "filename")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return quarantine_file("unreadable", "unreadable")
    table = list(csv.reader(io.StringIO(text, newline="")))
    if not table:
        return quarantine_file("empty", "empty")
    header, rows = table[0], table[1:]
    records = list(csv.DictReader(io.StringIO(text, newline="")))

    file_res, results = classify(date.fromisoformat(day), header, records, ruleset.file_rules, ruleset.rules, ruleset.ref)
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
            k = f"{cfg.validated_prefix}business_date={day}/{name}"
            put(k, _csv([header + ["flags", "source_line"]]
                        + [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in items]), "text/csv")
        else:
            k = f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"
            put(k, _csv([header + ["source_line"]] + [rows[r["line"] - 2] + [r["line"]] for r in items]), "text/csv")
            side = {"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}
            put(k + ".sidecar.json", json.dumps(side, indent=1).encode("utf-8"), "application/json")
        logger.info("zone.written", extra={"boundary": "lambda->s3", "key": k, "record_count": len(items)})

    counts = Counter(r["route"] for r in results)
    m = manifest(len(rows), "accepted", counts,
                 dict(Counter(r["reason"] for r in results if r["route"] == "quarantine")))
    logger.info("file.processed", extra={"boundary": "lambda->s3", "key": key, "record_count": len(rows)})
    return {"status": "processed", "manifest": m}


def _code(err):
    return str(err.response.get("Error", {}).get("Code", ""))


def _s3(call):
    """Run one S3 call. Transient failures become RecoverableError; anything else propagates unchanged."""
    try:
        return call()
    except ClientError as e:
        status = e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        if _code(e) in TRANSIENT_CODES or status >= 500:
            raise RecoverableError(_code(e) or "ServerError") from None
        raise


def _read_manifest(s3, bucket, key):
    """The stored manifest, or None if there isn't one yet."""
    try:
        return json.loads(_s3(lambda: s3.get_object(Bucket=bucket, Key=key))["Body"].read())
    except ClientError as e:
        if _code(e) in ("NoSuchKey", "404"):
            return None
        raise


def _csv(table):
    """CSV bytes exactly as Day 3's csv.writer produces them (\\r\\n line endings)."""
    buf = io.StringIO()
    csv.writer(buf).writerows(table)
    return buf.getvalue().encode("utf-8")
