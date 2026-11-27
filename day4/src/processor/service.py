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

NOT_FOUND_CODES = {"NoSuchKey", "404", "NotFound"}
CSV_TYPE = "text/csv"
JSON_TYPE = "application/json"


def _code(e):
    return e.response.get("Error", {}).get("Code", "")


def _status(e):
    return e.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) or 0


def _is_not_found(e):
    return _code(e) in NOT_FOUND_CODES or _status(e) == 404


def _is_transient(e):
    return _code(e) in TRANSIENT_CODES or _status(e) >= 500


def _recoverable(e):
    """The message is the AWS error code only (an identifier), never the raw exception text."""
    err = RecoverableError(_code(e))
    err.error_code = _code(e)
    return err


def _get(s3, bucket, key):
    """Return the object's bytes, or None if it does not exist. Transient errors raise RecoverableError;
    any other ClientError is re-raised unchanged."""
    try:
        return s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if _is_not_found(e):
            return None
        if _is_transient(e):
            raise _recoverable(e) from e
        raise


def _put(s3, bucket, key, body, content_type, cid, sha):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType=content_type,
                      Metadata={"correlation-id": cid, "source-sha256": sha})
    except ClientError as e:
        if _is_transient(e):
            raise _recoverable(e) from e
        raise


def _csv_bytes(rows):
    buf = io.StringIO(newline="")
    csv.writer(buf).writerows(rows)          # same writer as Day 3: byte-identical files
    return buf.getvalue().encode("utf-8")


def _json_bytes(obj):
    return json.dumps(obj, indent=1).encode("utf-8")   # same as Day 3: no trailing newline


def _parse(raw):
    """Return (header, rows). header is None for an empty file. Blank lines are not records.
    Raises UnicodeDecodeError or csv.Error for bytes that are not a readable CSV."""
    reader = csv.reader(io.StringIO(raw.decode("utf-8"), newline=""))
    header = next(reader, None)
    if not header:
        return None, []
    return header, [r for r in reader if r]


def _as_record(header, row):
    """A row as csv.DictReader would give it (what Day 3's classifier saw)."""
    rec = dict(zip(header, row))
    for name in header[len(row):]:
        rec[name] = None
    if len(row) > len(header):
        rec[None] = row[len(header):]
    return rec


def _quarantine_key(cfg, reason, day, name):
    return f"{cfg.quarantine_prefix}{reason}/business_date={day}/{name}"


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
        logger.warning("file.ignored", extra={"bucket": bucket, "key": key})
        return {"status": "ignored"}

    name = key.rsplit("/", 1)[-1]
    raw = _get(s3, bucket, key)
    if raw is None:
        logger.warning("file.missing", extra={"bucket": bucket, "key": key, "error_type": "NoSuchKey"})
        return {"status": "missing"}
    sha = hashlib.sha256(raw).hexdigest()

    try:
        file_date = business_date(name)
        day = file_date.isoformat()
    except FileNameError:
        file_date, day = None, "unknown"

    manifest_key = f"{cfg.manifest_prefix}business_date={day}/{name}.manifest.json"
    stored = _get(s3, bucket, manifest_key)
    if stored is not None:
        try:
            old = json.loads(stored)
        except ValueError:
            old = {}                                   # unreadable manifest: treat the file as not done
        if (old.get("source_sha256"), old.get("rules_sha256"), old.get("ref_data_sha256")) == \
                (sha, ruleset.rules_sha256, ruleset.ref_data_sha256):
            logger.info("file.already_processed", extra={"bucket": bucket, "key": key})
            return {"status": "already_processed", "manifest": old}

    try:
        header, rows = _parse(raw)
        readable = True
    except (UnicodeDecodeError, csv.Error):
        header, rows, readable = None, [], False

    whole = None                                       # (reason, rule) when the whole file is rejected
    results = []
    if file_date is None:
        whole = ("filename", "filename")
    elif not readable:
        whole = ("unreadable", "unreadable")
    elif header is None:
        whole = ("empty", "empty")
    else:
        records = [_as_record(header, r) for r in rows]
        file_res, results = classify(file_date, header, records, ruleset.file_rules, ruleset.rules, ruleset.ref)
        if file_res["route"] == "quarantine":
            whole = (file_res["reason"], file_res["rule"])

    outputs = []                                       # (key, body, content_type, record_count, zone log)
    counts = Counter(r["route"] for r in results)
    if whole:
        reason, rule = whole
        qkey = _quarantine_key(cfg, reason, day, name)
        if reason in ("filename", "unreadable", "empty"):
            body = raw                                 # nothing trustworthy to rewrite: keep the raw bytes
        else:
            body = _csv_bytes([header + ["source_line"]] + [r + [i + 2] for i, r in enumerate(rows)])
        side = {"source_key": key, "correlation_id": cid, "reason": reason, "records": [{"file_rule": rule}]}
        outputs.append((qkey, body, CSV_TYPE, len(rows), False))
        outputs.append((qkey + ".sidecar.json", _json_bytes(side), JSON_TYPE, len(rows), False))
        quarantined = {reason: len(rows)}
        file_route = "quarantine"
    else:
        ok = [r for r in results if r["route"] in ("validated", "flagged")]
        if ok:
            vkey = f"{cfg.validated_prefix}business_date={day}/{name}"
            table = [header + ["flags", "source_line"]]
            table += [rows[r["line"] - 2] + [";".join(r["flags"]), r["line"]] for r in ok]
            outputs.append((vkey, _csv_bytes(table), CSV_TYPE, len(ok), True))
        by_reason = defaultdict(list)
        for r in results:
            if r["route"] == "quarantine":
                by_reason[r["reason"]].append(r)
        for reason, items in by_reason.items():
            qkey = _quarantine_key(cfg, reason, day, name)
            table = [header + ["source_line"]] + [rows[r["line"] - 2] + [r["line"]] for r in items]
            side = {"source_key": key, "correlation_id": cid, "reason": reason,
                    "records": [{"source_line": r["line"], "rule_id": r["rule"]} for r in items]}
            outputs.append((qkey, _csv_bytes(table), CSV_TYPE, len(items), True))
            outputs.append((qkey + ".sidecar.json", _json_bytes(side), JSON_TYPE, len(items), False))
        quarantined = {reason: len(items) for reason, items in by_reason.items()}
        file_route = "accepted"

    manifest = {
        "source_key": key, "source_sha256": sha, "business_date": day, "correlation_id": cid,
        "rules_sha256": ruleset.rules_sha256, "ref_data_sha256": ruleset.ref_data_sha256,
        "rows_in": len(rows), "file_route": file_route,
        "validated": counts["validated"], "flagged": counts["flagged"], "duplicates": counts["duplicate"],
        "quarantined": quarantined,
    }
    manifest["balanced"] = (manifest["validated"] + manifest["flagged"] + manifest["duplicates"]
                            + counts["skipped"] + sum(quarantined.values())) == len(rows)

    for out_key, body, ctype, n, log_zone in outputs:
        _put(s3, bucket, out_key, body, ctype, cid, sha)
        if log_zone:
            logger.info("zone.written", extra={"bucket": bucket, "key": out_key, "record_count": n})
    # the manifest marks the file as done, so it is written last: a crash before this line means a clean retry
    _put(s3, bucket, manifest_key, _json_bytes(manifest), JSON_TYPE, cid, sha)

    if whole:
        logger.warning("file.quarantined", extra={"bucket": bucket, "key": outputs[0][0], "record_count": len(rows)})
        return {"status": "quarantined", "manifest": manifest}
    logger.info("file.processed", extra={"bucket": bucket, "key": key, "record_count": len(rows)})
    return {"status": "processed", "manifest": manifest}
