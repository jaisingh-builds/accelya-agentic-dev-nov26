"""Lambda entry point. Thin on purpose: unpack the S3 event, set the correlation_id, call the service,
log the outcome and let failures surface. All business logic is in service.py / validator.py."""
import re
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

from config import load_config
from log import build_logger
from service import RecoverableError, load_ruleset, process_object

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
s3 = boto3.client("s3")
CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json, correlation_id
_ruleset = None


def _rules():
    global _ruleset
    if _ruleset is None:
        _ruleset = load_ruleset(CFG)
        logger.debug("rules.loaded", extra={"record_count": len(_ruleset.rules)})
    return _ruleset


def _correlation_id(bucket, key, request_id):
    """Uploader's x-amz-meta-correlation-id if present and valid, else mint one. Returns (cid, size, minted)."""
    try:
        head = s3.head_object(Bucket=bucket, Key=key)
        cid, size = head.get("Metadata", {}).get("correlation-id", ""), head.get("ContentLength")
    except ClientError:
        cid, size = "", None
    if CID_OK.fullmatch(cid or ""):
        return cid, size, False
    return f"m4-{request_id[:12]}", size, True


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    statuses = []
    for rec in event.get("Records", []):
        bucket = rec["s3"]["bucket"]["name"]
        key = unquote_plus(rec["s3"]["object"]["key"])
        cid, size, minted = _correlation_id(bucket, key, context.aws_request_id)
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("metadata.missing", extra={"boundary": "s3->lambda", "key": key})
        logger.info("file.received", extra={"boundary": "s3->lambda", "bucket": bucket, "key": key, "bytes": size})
        try:
            statuses.append(process_object(s3, CFG, _rules(), bucket, key, cid, logger)["status"])
        except RecoverableError as e:
            logger.error("file.retry", extra={"boundary": "lambda->s3", "error_type": "RecoverableError",
                                              "error_code": str(e)[:64]})
            raise
        except Exception as e:
            logger.error("file.failed", extra={"boundary": "internal", "error_type": type(e).__name__})
            raise
    return {"files": len(statuses), "statuses": statuses}
