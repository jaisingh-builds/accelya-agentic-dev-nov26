"""Accelya M1 row-counter Lambda: counts data rows in ticket-issue CSV files dropped in the landing/ zone.

Hop S3 -> Lambda (docs/service-boundary-6q.md):
  1 Push/pull : Push. S3 ObjectCreated notification on landing/*.csv invokes this function.
  2 Sync/async: Async. S3 does not wait; Lambda retries a failed invoke 2 times (EventInvokeConfig), then drops it.
  3 Payload   : S3 event JSON - Records[].s3.bucket.name, object.key, object.size. AWS owns and versions it.
  4 Role      : S3 needs lambda:InvokeFunction (resource policy pinned to this bucket + account).
                Function role: s3:GetObject on landing/* and CreateLogStream/PutLogEvents on its own log group.
  5 Failure   : S3 read errors -> ERROR log + re-raise (retryable). Malformed CSV -> ERROR log, no raise
                (the same bytes will fail again). No DLQ yet - SQS failure handling arrives on Day 6.
  6 Corr. ID  : x-amz-meta-correlation-id on the object if the uploader set one, else minted here;
                written on every application log line.

Logs carry identifiers and counts only - never rows, PNRs, ticket numbers or fare amounts.
"""
import codecs
import csv
import json
import os
import re
import sys
import time
import uuid
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import BotoCoreError, ClientError

SERVICE = "accelya-m1-row-counter"
LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
EXPECTED_HEADER = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair",
                   "issue_date", "fare_amount", "currency", "agency_iata"]
KEY_PATTERN = re.compile(r"ticket_issue_([A-Z0-9]{2})_\d{4}-\d{2}-\d{2}\.csv$")

s3 = boto3.client("s3")


class MalformedFile(Exception):
    """The object was read but is not a valid ticket-issue CSV. Retrying cannot fix it."""


def emit(level, message, correlation_id, **fields):
    """Write one structured log line."""
    sys.stdout.write(json.dumps({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "service": SERVICE,
        "learner_id": LEARNER_ID,
        "correlation_id": correlation_id,
        "message": message,
        **fields,
    }) + "\n")


def _airline_code(key):
    """ticket_issue_<AIRLINE>_<date>.csv -> "<AIRLINE>"; None if the key does not follow the convention."""
    match = KEY_PATTERN.search(key)
    return match.group(1) if match else None


def _count_rows(bucket, key):
    """Stream the object and count data rows. Memory stays flat whatever the file size."""
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    reader = csv.reader(codecs.getreader("utf-8-sig")(body))
    try:
        header = next(reader, None)
        if header is None:
            raise MalformedFile("empty file")
        if [column.strip() for column in header] != EXPECTED_HEADER:
            raise MalformedFile("unexpected header")
        rows = 0
        for row in reader:
            if not any(field.strip() for field in row):
                continue
            if len(row) != len(EXPECTED_HEADER):
                raise MalformedFile(f"line {reader.line_num}: {len(row)} columns, expected {len(EXPECTED_HEADER)}")
            rows += 1
        return rows
    except (UnicodeDecodeError, csv.Error) as e:
        raise MalformedFile(type(e).__name__) from e
    finally:
        body.close()


def handler(event, context):
    counted = malformed = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        cid = f"m1-{context.aws_request_id[:8]}-{uuid.uuid4().hex[:6]}"
        started = time.time()
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
            cid = head.get("Metadata", {}).get("correlation-id") or cid
            rows = _count_rows(bucket, key)
        except (ClientError, BotoCoreError) as e:
            code = e.response["Error"]["Code"] if isinstance(e, ClientError) else type(e).__name__
            emit("ERROR", "file.read_failed", cid, boundary="lambda->s3", bucket=bucket, key=key, error_code=code)
            raise
        except MalformedFile as e:
            emit("ERROR", "file.malformed", cid, boundary="s3->lambda", bucket=bucket, key=key, reason=str(e))
            malformed += 1
            continue
        emit("INFO", "file.rows_counted", cid,
             boundary="s3->lambda", bucket=bucket, key=key, airline_code=_airline_code(key),
             bytes=head["ContentLength"], record_count=rows,
             duration_ms=int((time.time() - started) * 1000))
        counted += 1
    return {"files_counted": counted, "files_malformed": malformed}
