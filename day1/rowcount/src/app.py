"""Accelya M1 row-count Lambda.

Triggered by S3 ObjectCreated on raw/*.csv. Streams each object, counts data rows
(header excluded, blank lines skipped, quoted newlines handled), logs the count.

Boundaries (full answers in ../BOUNDARY.md):
  S3 -> Lambda       async push, retried 2x by Lambda on unhandled error
  Lambda -> S3       sync GetObject on raw/* only
  Lambda -> Logs     one JSON object per line, identifiers and counts only
"""
import csv
import io
import json
import os
import sys
import time
import uuid
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import BotoCoreError, ClientError

SERVICE = "accelya-m1-rowcount"
LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
RAW_PREFIX = os.environ.get("RAW_PREFIX", "raw/")

s3 = boto3.client("s3")


def emit(level, message, correlation_id, **fields):
    """One structured log line. Callers pass identifiers and counts only."""
    line = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "service": SERVICE,
        "learner_id": LEARNER_ID,
        "correlation_id": correlation_id,
        "message": message,
        **fields,
    }
    sys.stdout.write(json.dumps(line) + "\n")


def _mint_correlation_id(request_id):
    return f"rc-{request_id[:8]}-{uuid.uuid4().hex[:6]}"


def count_rows(stream):
    """Return (data_rows, malformed_rows, header_columns) for a CSV byte stream.

    data_rows      : non-blank rows after the header
    malformed_rows : data rows whose column count differs from the header
    Raises UnicodeDecodeError / csv.Error on unreadable input.
    """
    text = io.TextIOWrapper(stream, encoding="utf-8-sig", newline="")
    reader = csv.reader(text)
    header = next((r for r in reader if any(c.strip() for c in r)), None)
    if header is None:
        return 0, 0, 0
    width = len(header)
    data_rows = malformed = 0
    for row in reader:
        if not any(c.strip() for c in row):
            continue
        data_rows += 1
        if len(row) != width:
            malformed += 1
    return data_rows, malformed, width


def _process_record(record, request_id):
    bucket = record["s3"]["bucket"]["name"]
    key = unquote_plus(record["s3"]["object"]["key"])
    cid = _mint_correlation_id(request_id)

    if not key.startswith(RAW_PREFIX) or not key.lower().endswith(".csv"):
        emit("WARNING", "file.skipped", cid, boundary="s3->lambda",
             bucket=bucket, key=key, reason="not raw/*.csv")
        return None

    started = time.time()
    try:
        resp = s3.get_object(Bucket=bucket, Key=key)
    except ClientError as e:
        emit("ERROR", "s3.get_object.failed", cid, boundary="lambda->s3",
             bucket=bucket, key=key, error_code=e.response.get("Error", {}).get("Code", "Unknown"))
        raise                                  # transient or not, let async retry decide
    except BotoCoreError as e:
        emit("ERROR", "s3.get_object.failed", cid, boundary="lambda->s3",
             bucket=bucket, key=key, error_code=type(e).__name__)
        raise

    cid = resp.get("Metadata", {}).get("correlation-id") or cid
    size = resp.get("ContentLength")

    try:
        rows, malformed, columns = count_rows(resp["Body"])
    except (UnicodeDecodeError, csv.Error) as e:
        # Same bytes will fail the same way on retry: log and stop, don't raise.
        emit("ERROR", "file.unparseable", cid, boundary="s3->lambda",
             bucket=bucket, key=key, bytes=size, error_type=type(e).__name__)
        return None
    except (ClientError, BotoCoreError) as e:   # stream dropped mid-read
        emit("ERROR", "s3.stream.failed", cid, boundary="lambda->s3",
             bucket=bucket, key=key, error_type=type(e).__name__)
        raise
    finally:
        resp["Body"].close()

    emit("INFO", "file.counted", cid, boundary="s3->lambda",
         bucket=bucket, key=key, bytes=size, record_count=rows,
         malformed_count=malformed, column_count=columns,
         duration_ms=int((time.time() - started) * 1000))
    return rows


def handler(event, context):
    request_id = getattr(context, "aws_request_id", "local")
    counted = failed = total_rows = 0
    for record in event.get("Records", []):
        rows = _process_record(record, request_id)
        if rows is None:
            failed += 1
        else:
            counted += 1
            total_rows += rows
    return {"files_counted": counted, "files_skipped_or_failed": failed, "total_rows": total_rows}
