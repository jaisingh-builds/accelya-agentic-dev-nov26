"""Upload watcher: logs one JSON line per file copied into the bucket and flags duplicates.

Boundary S3 -> Lambda : async push (ObjectCreated), retried 2x by Lambda.
Boundary Lambda -> S3 : sync HeadObject (x-amz-meta-correlation-id) and ListObjectVersions
                        (duplicate check: same key + same ETag as an earlier version).
Logs follow docs/LOGGING_CONTRACT.md: identifiers and counts only, never file contents.

Duplicate rule: the bucket is versioned, so every upload of a key is kept as a version.
attempt = how many versions of this key, up to and including this one, have this ETag.
attempt 1 -> INFO file.copied_in; attempt > 1 -> WARNING file.duplicate_detected.
Only same-key resends are detected; identical content under a different key is not.
"""
import json
import os
import re
import sys
import time
import uuid
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import BotoCoreError, ClientError

SERVICE = os.environ.get("SERVICE_NAME", "accelya-m1-watcher")
LEARNER_ID = os.environ.get("LEARNER_ID", "unknown")
SAFE_KEY = re.compile(r"[^A-Za-z0-9/_.=-]")
SAFE_CID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")

s3 = boto3.client("s3")


def emit(level, message, correlation_id, boundary, **fields):
    line = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "level": level,
        "service": SERVICE,
        "correlation_id": correlation_id,
        "boundary": boundary,
        "message": message,
        "learner_id": LEARNER_ID,
        **{k: v for k, v in fields.items() if v is not None},   # contract: no nulls
    }
    sys.stdout.write(json.dumps(line) + "\n")


def _safe_key(key):
    """Keys with spaces or odd characters are logged with those replaced by '_'."""
    return SAFE_KEY.sub("_", key)[:256]


def _correlation_id(bucket, key, request_id):
    minted = f"w-{request_id[:8]}-{uuid.uuid4().hex[:6]}"
    try:
        cid = s3.head_object(Bucket=bucket, Key=key).get("Metadata", {}).get("correlation-id", "")
    except ClientError as e:
        emit("ERROR", "s3.head_object.failed", minted, "lambda->s3",
             bucket=bucket, key=_safe_key(key), error_type="ClientError",
             error_code=e.response.get("Error", {}).get("Code", "Unknown"))
        return minted
    except BotoCoreError as e:
        emit("ERROR", "s3.head_object.failed", minted, "lambda->s3",
             bucket=bucket, key=_safe_key(key), error_type=type(e).__name__)
        return minted
    return cid if SAFE_CID.match(cid or "") else minted


def _upload_attempt(bucket, key, etag, version_id, cid):
    """Return how many versions of `key`, up to this one, share `etag` (1 = first time).

    Returns None if the check can't be made (no ETag, or S3 refused); the caller then
    logs the file as received without a duplicate verdict.
    """
    if not etag:
        return None
    etag = etag.strip('"')
    versions = []
    try:
        pages = s3.get_paginator("list_object_versions").paginate(Bucket=bucket, Prefix=key)
        for page in pages:
            versions += [v for v in page.get("Versions", []) if v["Key"] == key]
    except ClientError as e:
        emit("ERROR", "s3.list_versions.failed", cid, "lambda->s3",
             bucket=bucket, key=_safe_key(key), error_type="ClientError",
             error_code=e.response.get("Error", {}).get("Code", "Unknown"))
        return None
    except BotoCoreError as e:
        emit("ERROR", "s3.list_versions.failed", cid, "lambda->s3",
             bucket=bucket, key=_safe_key(key), error_type=type(e).__name__)
        return None
    # Only count versions up to this upload, so a late-running invocation isn't
    # confused by resends that arrived after it.
    this = next((v for v in versions if v.get("VersionId") == version_id), None)
    cutoff = this["LastModified"] if this else None
    same = [v for v in versions
            if v.get("ETag", "").strip('"') == etag
            and (cutoff is None or v["LastModified"] <= cutoff)]
    return max(len(same), 1)


def handler(event, context):
    request_id = getattr(context, "aws_request_id", "local")
    files = duplicates = 0
    for record in event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        obj = record["s3"]["object"]
        key = unquote_plus(obj["key"])
        size = obj.get("size")
        cid = _correlation_id(bucket, key, request_id)
        attempt = _upload_attempt(bucket, key, obj.get("eTag"), obj.get("versionId"), cid)
        if attempt and attempt > 1:
            emit("WARNING", "file.duplicate_detected", cid, "s3->lambda",
                 bucket=bucket, key=_safe_key(key), bytes=size, attempt=attempt)
            duplicates += 1
        else:
            emit("INFO", "file.copied_in", cid, "s3->lambda",
                 bucket=bucket, key=_safe_key(key), bytes=size, attempt=attempt)
        files += 1
    return {"files": files, "duplicates": duplicates}
