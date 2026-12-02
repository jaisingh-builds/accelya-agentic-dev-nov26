"""Lambda entry point. Thin on purpose: unpack the S3 event, set the correlation_id, call the service,
log the outcome and let failures surface. All business logic is in service.py / validator.py.

LAB 3: finish handler() with your AI assistant (prompt: day4/prompts/m4-processor-prompt.md, part B).
Done when: python3 day4/tests/run_tests.py shows logging 6/6.
"""
import re
from urllib.parse import unquote_plus     # noqa: F401  (S3 event keys are URL-encoded)

import boto3
from botocore.exceptions import ClientError    # noqa: F401

from config import load_config
from log import build_logger
from service import RecoverableError, load_ruleset, process_object   # noqa: F401

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
s3 = boto3.client("s3")
CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json, correlation_id
_ruleset = None


def _rules():
    """Load the rules once per container (cold start), not once per file."""
    global _ruleset
    if _ruleset is None:
        _ruleset = load_ruleset(CFG)
        logger.debug("rules.loaded", extra={"record_count": len(_ruleset.rules)})
    return _ruleset


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    """Process each S3 record: resolve correlation_id, call service, log outcome."""
    statuses = []
    for rec in event["Records"]:
        bucket = rec["s3"]["bucket"]["name"]
        key = unquote_plus(rec["s3"]["object"]["key"])
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
            cid = head.get("Metadata", {}).get("correlation-id", "")
            size = head.get("ContentLength", 0)
        except ClientError:
            cid, size = "", 0
        if not cid or not CID_OK.match(cid):
            cid = f"m4-{context.aws_request_id[:12]}"
            logger.set_correlation_id(cid)
            logger.warning("metadata.missing", extra={
                "boundary": "s3->lambda", "key": key})
        else:
            logger.set_correlation_id(cid)
        logger.info("file.received", extra={
            "boundary": "s3->lambda", "bucket": bucket, "key": key, "bytes": size})
        try:
            result = process_object(s3, CFG, _rules(), bucket, key, cid, logger)
            statuses.append(result["status"])
        except RecoverableError as e:
            code = e.__cause__.response["Error"]["Code"] if e.__cause__ else "Unknown"
            logger.error("file.retry", extra={
                "boundary": "lambda->s3", "key": key,
                "error_type": "RecoverableError", "error_code": code})
            raise
        except Exception as e:
            logger.error("file.failed", extra={
                "boundary": "internal", "key": key,
                "error_type": type(e).__name__})
            raise
    return {"files": len(event["Records"]), "statuses": statuses}
