"""Accelya M1 ingest Lambda.

Boundary 1  S3(landing) -> Lambda : async push, S3 event notification for *.csv in the landing bucket.
Boundary 2  Lambda -> S3(raw)     : sync CopyObject into raw/, then DeleteObject from landing (a "move").
Boundary 3  Lambda -> STS         : sync call, ingest role assumes the reader role.
Boundary 4  Lambda -> S3          : sync call with the *reader* role's temporary credentials.

Logging rule (preview of the Day 2 logging contract):
  one JSON object per line, always a correlation_id, never the file contents.
"""
import csv
import json
import os
import re
import sys
import time
import uuid
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
RAW_BUCKET = os.environ.get("RAW_BUCKET", "")
RAW_PREFIX = os.environ.get("RAW_PREFIX", "raw/")
PROBE_ROLE_ARN = os.environ.get("PROBE_ROLE_ARN", "")
PROBE_EXTERNAL_ID = os.environ.get("PROBE_EXTERNAL_ID", "")

s3 = boto3.client("s3")
sts = boto3.client("sts")

_COLD_START = True          # module scope survives between warm invocations
_INIT_AT = time.time()

# ticket_issue_<AIRLINE>_<YYYY-MM-DD>.csv  ->  airline_code
_KEY_PATTERN = re.compile(r"ticket_issue_([A-Z0-9]{2})_\d{4}-\d{2}-\d{2}\.csv$")

# S3 errors a retry cannot fix: log and drop instead of burning 2 async retries.
# PreconditionFailed = the landing object was overwritten after we counted it; the new
# upload fires its own event, so this one is stale.
_NON_RETRYABLE = {"NoSuchKey", "AccessDenied", "403", "404", "PreconditionFailed"}


def emit(level, message, correlation_id, **fields):
    """Write one structured log line. Day 4 replaces this with Powertools Logger."""
    line = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "service": "accelya-m1-ingest",
        "learner_id": LEARNER_ID,
        "correlation_id": correlation_id,
        "message": message,
        **fields,
    }
    sys.stdout.write(json.dumps(line) + "\n")


def _correlation_id(bucket, key, request_id):
    """Use x-amz-meta-correlation-id if the uploader set one, else mint one.

    Returns (correlation_id, head) - head is the HeadObject response, or {} if it failed.
    """
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
    except ClientError:
        head = {}
    cid = head.get("Metadata", {}).get("correlation-id")
    return cid or f"m1-{request_id[:8]}-{uuid.uuid4().hex[:6]}", head


def _airline_code(key):
    """Parse the airline code from the object key; None if the name doesn't follow the convention."""
    match = _KEY_PATTERN.search(key)
    return match.group(1) if match else None


def _count_records(bucket, key):
    """Count CSV data rows, streaming (bounded memory) and without ever logging them.

    csv.reader keeps a quoted field that contains a newline as one row; blank rows and the
    header are not counted. Returns (record_count, etag of the version that was counted).
    """
    obj = s3.get_object(Bucket=bucket, Key=key)
    reader = csv.reader(raw.decode("utf-8-sig") for raw in obj["Body"].iter_lines())
    next(reader, None)                                          # header
    return sum(1 for row in reader if any(cell.strip() for cell in row)), obj.get("ETag")


def _move_to_raw(landing_bucket, key, etag, head, correlation_id, record_count):
    """Copy the counted object into RAW_BUCKET/RAW_PREFIX, then delete it from landing.

    Idempotent: a retry overwrites the same raw key and re-issues the delete.
    CopySourceIfMatch guarantees raw/ receives exactly the bytes that were counted.
    The correlation id travels on as x-amz-meta-correlation-id for the next hop.
    """
    raw_key = RAW_PREFIX + key
    metadata = {**head.get("Metadata", {}),
                "correlation-id": correlation_id, "record-count": str(record_count)}
    copy_args = {"Bucket": RAW_BUCKET, "Key": raw_key,
                 "CopySource": {"Bucket": landing_bucket, "Key": key},
                 "Metadata": metadata, "MetadataDirective": "REPLACE"}
    if etag:
        copy_args["CopySourceIfMatch"] = etag
    if head.get("ContentType"):
        copy_args["ContentType"] = head["ContentType"]
    s3.copy_object(**copy_args)
    s3.delete_object(Bucket=landing_bucket, Key=key)
    return raw_key


def _s3_failure(message, boundary, correlation_id, bucket, key, error):
    """Log an S3 ClientError at ERROR; re-raise only if a retry could help."""
    code = error.response["Error"]["Code"]
    retryable = code not in _NON_RETRYABLE
    emit("ERROR", message, correlation_id, boundary=boundary,
         bucket=bucket, key=key, error_code=code, retryable=retryable)
    if retryable:
        raise error                         # Lambda async retry (2 more attempts)


def _probe_reader_role(bucket, correlation_id):
    """Assume the reader role, then list validated/ with ITS credentials."""
    if not PROBE_ROLE_ARN:
        emit("INFO", "probe.skipped", correlation_id, reason="no PROBE_ROLE_ARN (fallback mode)")
        return
    params = {"RoleArn": PROBE_ROLE_ARN, "RoleSessionName": f"m1-{LEARNER_ID}"[:64]}
    if PROBE_EXTERNAL_ID:
        params["ExternalId"] = PROBE_EXTERNAL_ID
    try:
        creds = sts.assume_role(**params)["Credentials"]
    except ClientError as e:
        emit("ERROR", "probe.assume_role.denied", correlation_id,
             boundary="lambda->sts", error_code=e.response["Error"]["Code"],
             error=e.response["Error"]["Message"][:300],
             external_id_sent=bool(PROBE_EXTERNAL_ID))
        return
    reader_s3 = boto3.client(
        "s3",
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )
    emit("INFO", "probe.assume_role.ok", correlation_id, boundary="lambda->sts",
         expires=creds["Expiration"].isoformat())
    for prefix in ("validated/", "raw/"):   # first is allowed, second must be denied
        try:
            resp = reader_s3.list_objects_v2(Bucket=bucket, Prefix=prefix, MaxKeys=5)
            emit("INFO", "probe.list.ok", correlation_id, boundary="lambda->s3(reader)",
                 prefix=prefix, key_count=resp.get("KeyCount", 0))
        except ClientError as e:
            emit("WARNING", "probe.list.denied", correlation_id, boundary="lambda->s3(reader)",
                 prefix=prefix, error_code=e.response["Error"]["Code"])


def handler(event, context):
    global _COLD_START
    cold = _COLD_START
    _COLD_START = False

    if not RAW_BUCKET:
        emit("ERROR", "config.missing", f"m1-{context.aws_request_id[:8]}",
             boundary="lambda.config", variable="RAW_BUCKET")
        raise RuntimeError("RAW_BUCKET is not set")

    files = moved = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]          # the landing bucket
        key = unquote_plus(record["s3"]["object"]["key"])
        cid, head = _correlation_id(bucket, key, context.aws_request_id)
        airline_code = _airline_code(key)
        started = time.time()
        try:
            rows, etag = _count_records(bucket, key)
        except ClientError as e:
            _s3_failure("file.read.failed", "lambda->s3(landing)", cid, bucket, key, e)
            continue
        except (UnicodeDecodeError, csv.Error) as e:
            # Same bytes will fail again: don't retry, and don't promote bad data to raw/.
            emit("ERROR", "file.parse.failed", cid, boundary="csv.parse",
                 bucket=bucket, key=key, error_type=type(e).__name__, retryable=False,
                 action="left in landing for manual review")
            continue
        emit("INFO", "file.received", cid,
             boundary="s3->lambda", bucket=bucket, key=key, bytes=head.get("ContentLength"),
             airline_code=airline_code, record_count=rows, cold_start=cold,
             init_age_s=round(started - _INIT_AT, 1),
             memory_limit_mb=int(context.memory_limit_in_mb),
             duration_ms=int((time.time() - started) * 1000))
        files += 1

        try:
            raw_key = _move_to_raw(bucket, key, etag, head, cid, rows)
        except ClientError as e:
            _s3_failure("file.move.failed", "lambda->s3(raw)", cid, bucket, key, e)
            continue
        emit("INFO", "file.moved", cid, boundary="lambda->s3(raw)",
             from_bucket=bucket, from_key=key, to_bucket=RAW_BUCKET, to_key=raw_key,
             airline_code=airline_code, record_count=rows)
        moved += 1
        _probe_reader_role(RAW_BUCKET, cid)

    return {"files": files, "moved": moved, "cold_start": cold}
