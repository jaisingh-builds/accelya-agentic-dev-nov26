"""Accelya M1 row-counter Lambda: counts data rows in each CSV uploaded to raw/.

Runs beside the ingest Lambda. S3 allows only one direct notification per
prefix, and the ingest Lambda already has raw/, so this function is triggered
through EventBridge instead.

Hop: S3 -> EventBridge -> Lambda
1 Push/pull : Push. S3 sends "Object Created" to EventBridge; a rule invokes the Lambda.
2 Sync/async: Async. Lambda retries a failed invoke 2 more times, then drops it.
3 Payload   : EventBridge S3 event (detail.bucket.name, detail.object.key, detail.object.size).
              AWS owns and versions it. Direct S3 "Records" events are accepted too.
4 Role      : accelya-m1-<id>-row-counter-role: s3:GetObject on raw/* (covers HeadObject),
              logs:CreateLogStream + logs:PutLogEvents on its own log group only.
5 Failure   : S3 errors are logged at ERROR and re-raised so Lambda retries.
              A malformed CSV is logged at ERROR and skipped, because a retry cannot fix it.
6 Corr. ID  : x-amz-meta-correlation-id if the uploader set one, else minted here.
              Written on every application log line.

Logging: one JSON object per line. Never logs row contents or fares, only identifiers and counts.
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
from botocore.exceptions import ClientError

SERVICE = "accelya-m1-row-counter"
LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
RAW_PREFIX = os.environ.get("RAW_PREFIX", "raw/")

s3 = boto3.client("s3")

_AIRLINE_FROM_KEY = re.compile(r"ticket_issue_([A-Z0-9]{2})_")


def emit(level, message, correlation_id, **fields):
    """Write one structured log line."""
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


def _objects(event):
    """Yield (bucket, key) from an EventBridge S3 event or a direct S3 notification.

    Both formats URL-encode the key (a space arrives as '+'), so decode it.
    """
    if "detail" in event:
        detail = event["detail"]
        yield detail["bucket"]["name"], unquote_plus(detail["object"]["key"])
        return
    for record in event.get("Records", []):
        yield record["s3"]["bucket"]["name"], unquote_plus(record["s3"]["object"]["key"])


def _airline_code(key):
    match = _AIRLINE_FROM_KEY.search(key)
    return match.group(1) if match else None


def _head(bucket, key, request_id):
    """Return (correlation_id, size_bytes). Raises ClientError on S3 failure."""
    head = s3.head_object(Bucket=bucket, Key=key)
    cid = head.get("Metadata", {}).get("correlation-id") or f"m1rc-{request_id[:8]}-{uuid.uuid4().hex[:6]}"
    return cid, head["ContentLength"]


def _count_rows(bucket, key):
    """Stream the CSV and count data rows (header and blank lines excluded).

    Uses the csv module so a quoted field containing a newline counts as one row.
    """
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    reader = csv.reader(codecs.getreader("utf-8-sig")(body))
    rows = sum(1 for row in reader if any(cell.strip() for cell in row))
    return max(rows - 1, 0)


def handler(event, context):
    counted, skipped, failed = 0, 0, 0
    for bucket, key in _objects(event):
        if not key.startswith(RAW_PREFIX) or not key.lower().endswith(".csv"):
            emit("INFO", "file.skipped", f"m1rc-{context.aws_request_id[:8]}",
                 bucket=bucket, key=key, reason="not a raw/ CSV")
            skipped += 1
            continue

        started = time.time()
        try:
            cid, size = _head(bucket, key, context.aws_request_id)
        except ClientError as e:
            emit("ERROR", "file.head.failed", f"m1rc-{context.aws_request_id[:8]}",
                 boundary="lambda->s3", bucket=bucket, key=key,
                 error_code=e.response["Error"]["Code"])
            raise

        try:
            rows = _count_rows(bucket, key)
        except ClientError as e:
            emit("ERROR", "file.get.failed", cid, boundary="lambda->s3", bucket=bucket, key=key,
                 error_code=e.response["Error"]["Code"])
            raise
        except (UnicodeDecodeError, csv.Error) as e:
            emit("ERROR", "file.parse.failed", cid, boundary="csv.parse", bucket=bucket, key=key,
                 error_type=type(e).__name__)
            failed += 1
            continue

        emit("INFO", "file.row_count", cid,
             boundary="s3->eventbridge->lambda", bucket=bucket, key=key, bytes=size,
             airline_code=_airline_code(key), row_count=rows,
             duration_ms=int((time.time() - started) * 1000))
        counted += 1

    return {"counted": counted, "skipped": skipped, "failed": failed}
