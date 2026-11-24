"""Accelya M1 ingest Lambda - counts ticket records in each CSV uploaded to raw/.

Boundary 1  S3 -> Lambda   : async push, S3 event notification on raw/*.csv.
Boundary 2  Lambda -> S3   : sync read of the uploaded object (head + streamed get).
Boundary 3  Lambda -> STS  : sync call, ingest role assumes the reader role.
Boundary 4  Lambda -> S3   : sync call with the *reader* role's temporary credentials.

Six questions, Boundary 1 + 2 (S3 -> Lambda -> S3 read):
  1 Push/pull : push - S3 event notification invokes the function; the function then pulls the object.
  2 Sync/async: S3->Lambda async (S3 does not wait); Lambda->S3 sync, bounded by the 30 s timeout.
  3 Payload   : S3 event JSON (Records[].s3.bucket.name, object.key), AWS-versioned. Object is a CSV
                with a header row; record_count = non-blank data rows after the header, parsed with
                the csv module so a quoted field containing a line break is still one record.
  4 Role      : ingest role - s3:GetObject on raw/* (also covers HeadObject) and
                logs:CreateLogStream/PutLogEvents on this function's log group only.
  5 Failure   : S3 read ClientError -> ERROR file.read_failed, re-raised so Lambda's async retry
                runs (2 more attempts), then the event is discarded (no DLQ in M1).
                Not UTF-8 / not CSV -> ERROR file.unparseable, NOT retried (a retry reads the
                same bytes). Non-.csv key -> INFO file.skipped.
  6 Corr. ID  : x-amz-meta-correlation-id on the object if the uploader set it, else minted
                here; written on every application log line.

Logging rule (preview of the Day 2 logging contract):
  one JSON object per line, always a correlation_id, never the file contents.
"""
import csv
import io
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
PROBE_ROLE_ARN = os.environ.get("PROBE_ROLE_ARN", "")
PROBE_EXTERNAL_ID = os.environ.get("PROBE_EXTERNAL_ID", "")

s3 = boto3.client("s3")
sts = boto3.client("sts")

_COLD_START = True          # module scope survives between warm invocations
_INIT_AT = time.time()

# ticket_issue_<AIRLINE>_<YYYY-MM-DD>.csv  ->  airline_code
_TICKET_FILE = re.compile(r"(?:^|/)ticket_issue_(?P<airline_code>[A-Z0-9]{2})_\d{4}-\d{2}-\d{2}\.csv$")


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


def _mint_correlation_id(request_id):
    return f"m1-{request_id[:8]}-{uuid.uuid4().hex[:6]}"


def _correlation_id(bucket, key, request_id):
    """Use x-amz-meta-correlation-id if the uploader set one, else mint one."""
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        cid = head.get("Metadata", {}).get("correlation-id")
        return cid or _mint_correlation_id(request_id), head["ContentLength"]
    except ClientError:
        # Not fatal here: get_object below hits the same permission and logs it at ERROR.
        return _mint_correlation_id(request_id), None


def _airline_code(key):
    """'raw/ticket_issue_AI_2026-11-23.csv' -> 'AI'; None if the key doesn't follow the convention."""
    match = _TICKET_FILE.search(key)
    return match.group("airline_code") if match else None


def _count_records(bucket, key):
    """Stream the CSV and count data records without ever logging them.

    Returns (record_count, malformed_count, column_count). Memory stays bounded:
    the object is read row by row, never loaded whole.
    Raises ClientError (S3 read), UnicodeDecodeError (not UTF-8) or csv.Error (broken CSV).
    """
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    text = io.TextIOWrapper(body, encoding="utf-8-sig", newline="")   # utf-8-sig drops an Excel BOM
    reader = csv.reader(text, strict=True)
    header = next(reader, None)
    if header is None:
        return 0, 0, 0
    records = malformed = 0
    for row in reader:
        if not any(field.strip() for field in row):
            continue                                   # blank line, not a record
        records += 1
        if len(row) != len(header):
            malformed += 1                             # counted, never logged
    return records, malformed, len(header)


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

    files = skipped = unparseable = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])

        if not key.lower().endswith(".csv"):
            # The S3 filter already limits to raw/*.csv; this guards manual or test invokes.
            emit("INFO", "file.skipped", _mint_correlation_id(context.aws_request_id),
                 boundary="s3->lambda", bucket=bucket, key=key, reason="not a .csv object")
            skipped += 1
            continue

        cid, size = _correlation_id(bucket, key, context.aws_request_id)
        airline_code = _airline_code(key)
        started = time.time()
        try:
            rows, malformed, columns = _count_records(bucket, key)
        except ClientError as e:
            emit("ERROR", "file.read_failed", cid, boundary="lambda->s3", bucket=bucket, key=key,
                 error_code=e.response["Error"]["Code"])
            raise   # async invoke: Lambda retries twice more, then discards (no DLQ in M1)
        except (UnicodeDecodeError, csv.Error) as e:
            # Same bytes on every retry, so don't re-raise. Log the type only - the
            # exception text can quote part of the file.
            emit("ERROR", "file.unparseable", cid, boundary="lambda->s3", bucket=bucket, key=key,
                 airline_code=airline_code, bytes=size, error_type=type(e).__name__)
            unparseable += 1
            continue

        emit("INFO", "file.received", cid,
             boundary="s3->lambda", bucket=bucket, key=key, bytes=size,
             airline_code=airline_code, record_count=rows, column_count=columns,
             malformed_record_count=malformed, cold_start=cold,
             init_age_s=round(started - _INIT_AT, 1),
             memory_limit_mb=int(context.memory_limit_in_mb),
             duration_ms=int((time.time() - started) * 1000))
        if malformed:
            emit("WARNING", "file.malformed_records", cid, boundary="lambda->s3", key=key,
                 malformed_record_count=malformed, column_count=columns)
        if rows == 0:
            emit("WARNING", "file.no_records", cid, boundary="lambda->s3", key=key, bytes=size)
        _probe_reader_role(bucket, cid)
        files += 1

    return {"files": files, "skipped": skipped, "unparseable": unparseable, "cold_start": cold}
