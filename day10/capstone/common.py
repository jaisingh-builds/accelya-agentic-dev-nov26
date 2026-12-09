import gzip
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
SDK_CONFIG = Config(connect_timeout=5, read_timeout=30,
                    retries={"total_max_attempts": 3, "mode": "standard"})


def validate_run(run):
    if not re.fullmatch(r"[A-Za-z0-9-]{1,32}", run):
        raise ValueError("run_id")
    return run


def need(*names):
    if any(not os.environ.get(n) or os.environ[n] in {"none", "<not deployed>"} for n in names):
        raise ValueError("missing_environment")


def client(service):
    return boto3.client(service, region_name="us-east-1", config=SDK_CONFIG)


def log(message, run, boundary="internal", level="INFO", **fields):
    print(json.dumps({"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "level": level, "service": f"accelya-m10-{os.environ.get('L', 'unknown')}-capstone",
                      "correlation_id": run, "boundary": boundary, "message": message,
                      "code_version": "local", **fields}), flush=True)


def fingerprint(rows):
    canonical = sorted(json.dumps(r, sort_keys=True, separators=(",", ":"), default=str) for r in rows)
    return {"count": len(canonical), "sha256": hashlib.sha256("\n".join(canonical).encode()).hexdigest()}


def read_object(s3, bucket, key):
    with s3.get_object(Bucket=bucket, Key=key)["Body"] as body:
        return body.read()


def json_records(s3, bucket, prefix):
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for record in page.get("Contents", []):
            if record["Size"] == 0:
                continue
            raw = read_object(s3, bucket, record["Key"])
            if raw.startswith(b"\x1f\x8b"):
                raw = gzip.decompress(raw)
            for line in raw.decode("utf-8").splitlines():
                if line.strip():
                    yield json.loads(line)


def table_rows(ddb, name):
    return [row for page in ddb.get_paginator("scan").paginate(TableName=name, ConsistentRead=True)
            for row in page.get("Items", [])]


def wait_for(check, timeout, interval=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = check()
        if result is not None:
            return result
        time.sleep(interval)
    raise TimeoutError("verification_timeout")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
