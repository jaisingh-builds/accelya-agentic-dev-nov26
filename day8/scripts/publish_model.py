#!/usr/bin/env python3
"""Package the refund-risk model and publish it, ONCE per version, to your bucket (Lab 2).

    python3 day8/scripts/publish_model.py         (after source day8/scripts/env.sh <id>)
-> s3://$B/models/refund-risk/<model_version>/model.tar.gz      (model.json + code/inference.py)

The tarball is reproducible (fixed order, times and owners), so its sha256 identifies the artefact.
Versions are immutable, like the ECR tags on Day 5: publishing the same bytes again is a no-op; publishing DIFFERENT
bytes under an existing version is refused. A changed model needs a new model_version in model.json (and an H5 review).
"""
import hashlib
import io
import json
import os
import sys
import tarfile
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

MODEL = Path(__file__).resolve().parents[1] / "model"


def build():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz", format=tarfile.USTAR_FORMAT) as tar:
        for arc, path in (("model.json", MODEL / "model.json"), ("code/inference.py", MODEL / "code" / "inference.py")):
            data = path.read_bytes()
            info = tarfile.TarInfo(arc)
            info.size, info.mtime, info.mode, info.uid, info.gid, info.uname, info.gname = len(data), 0, 0o644, 0, 0, "", ""
            tar.addfile(info, io.BytesIO(data))
    raw = buf.getvalue()
    # gzip writes the current time in its header; zero it so the same files give the same bytes
    return raw[:4] + b"\x00\x00\x00\x00" + raw[8:]


def main():
    bucket = os.environ.get("B")
    if not bucket:
        print("B is not set: source day8/scripts/env.sh <your-id>"); return 2
    version = json.loads((MODEL / "model.json").read_text())["model_version"]
    blob = build()
    sha = hashlib.sha256(blob).hexdigest()
    key = f"models/refund-risk/{version}/model.tar.gz"
    s3 = boto3.client("s3")
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        if head["Metadata"].get("sha256") == sha:
            print(f"{version}: already published, same bytes (sha256 {sha[:12]}…)  s3://{bucket}/{key}")
            return 0
        print(f"REFUSED: {version} already exists with different bytes. Versions are immutable: "
              f"bump model_version in day8/model/model.json"); return 1
    except ClientError as e:
        if e.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
            raise
    s3.put_object(Bucket=bucket, Key=key, Body=blob, Metadata={"sha256": sha, "model-version": version})
    print(f"{version}: published {len(blob)} bytes (sha256 {sha[:12]}…)  s3://{bucket}/{key}")
    print(f"next: deploy with ModelVersion={version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
