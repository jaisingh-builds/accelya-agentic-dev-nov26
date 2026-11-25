"""Accelya M1 - raw-zone CSV row-counter Lambda.

Counts the data rows (records minus the header) in each CSV settlement feed
uploaded under the raw/ prefix, and emits one structured log line per file.
It never logs file contents, PNRs, ticket numbers or fare amounts - only
identifiers and counts.

Service-boundary (6Q) - hop  S3 -> Lambda
  1 Push/pull : Push. S3 ObjectCreated notification invokes the Lambda.
  2 Sync/async: Async. S3 does not wait; failed async invokes retry twice.
  3 Payload   : S3 event JSON (Records[].s3.bucket.name, object.key, size).
                AWS owns and versions it. We treat only the key + size.
  4 Role      : Lambda execution role; minimum = s3:GetObject on raw/* only.
  5 Failure   : Per-file ClientError is logged at ERROR with the boundary
                name and skipped; the batch continues. No DLQ today.
  6 Corr. ID  : object metadata x-amz-meta-correlation-id if the uploader set
                one, else minted here and written on every application log line.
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

LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
SERVICE = "accelya-m1-rowcount"

# ticket_issue_<AIRLINE>_<date>.csv  ->  2-letter IATA airline code (domain detail)
_AIRLINE_RE = re.compile(r"_([A-Z]{2})_", re.ASCII)

s3 = boto3.client("s3")


def emit(level, message, correlation_id, **fields):
    """Write exactly one JSON log object per line (AGENTS.md logging contract)."""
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


def _airline_code(key):
    """Best-effort airline_code from the filename; None if the pattern is absent."""
    m = _AIRLINE_RE.search(key.rsplit("/", 1)[-1])
    return m.group(1) if m else None


def _correlation_id(bucket, key, request_id):
    """Reuse the uploader's correlation id if present, else mint one. Also returns size."""
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        cid = head.get("Metadata", {}).get("correlation-id")
        size = head.get("ContentLength")
        if cid:
            return cid, size
        return f"m1-{request_id[:8]}-{uuid.uuid4().hex[:6]}", size
    except ClientError as e:
        emit("WARNING", "head_object.failed", f"m1-{request_id[:8]}-{uuid.uuid4().hex[:6]}",
             boundary="s3->lambda", bucket=bucket, key=key,
             error_code=e.response["Error"]["Code"])
        return f"m1-{request_id[:8]}-{uuid.uuid4().hex[:6]}", None


def _count_rows(bucket, key):
    """Stream the object through csv.reader and count data rows (minus the header).

    csv.reader pulls additional lines when a quoted field contains a newline,
    so this stays correct for embedded-newline fields. Contents are never logged.
    """
    body = s3.get_object(Bucket=bucket, Key=key)["Body"]
    reader = csv.reader(codecs.getreader("utf-8")(body))
    total = sum(1 for row in reader if any(cell.strip() for cell in row))
    return max(total - 1, 0)  # drop the header row


def handler(event, context):
    files = 0
    errors = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        cid, size = _correlation_id(bucket, key, context.aws_request_id)
        started = time.time()
        try:
            rows = _count_rows(bucket, key)
        except ClientError as e:
            errors += 1
            emit("ERROR", "rowcount.failed", cid, boundary="lambda->s3",
                 bucket=bucket, key=key,
                 error_code=e.response["Error"]["Code"],
                 error=e.response["Error"]["Message"][:300])
            continue
        emit("INFO", "file.counted", cid, boundary="s3->lambda",
             bucket=bucket, key=key, bytes=size, airline_code=_airline_code(key),
             row_count=rows, duration_ms=int((time.time() - started) * 1000),
             memory_limit_mb=int(context.memory_limit_in_mb))
        files += 1

    return {"files": files, "errors": errors}
