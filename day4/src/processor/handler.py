"""Lambda entry point. Thin on purpose: unpack the S3 event, set the correlation_id, call the service,
log the outcome and let failures surface. All business logic is in service.py / validator.py.

"""
import re
from urllib.parse import unquote_plus     # S3 event keys are URL-encoded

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
    """Load the rules once per container (cold start), not once per file."""
    global _ruleset
    if _ruleset is None:
        _ruleset = load_ruleset(CFG)
        logger.debug("rules.loaded", extra={"record_count": len(_ruleset.rules)})
    return _ruleset


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    """For each S3 record in the event:
      1. bucket and key (unquote_plus the key)
      2. correlation_id = the object's x-amz-meta-correlation-id (head_object Metadata "correlation-id") if it
         matches CID_OK; otherwise mint "m4-" + context.aws_request_id[:12] and log WARNING metadata.missing
      3. logger.set_correlation_id(cid), then INFO file.received (boundary s3->lambda, bucket, key, bytes)
      4. process_object(s3, CFG, _rules(), bucket, key, cid, logger)
      5. RecoverableError -> ERROR file.retry (error_type "RecoverableError", error_code = the AWS code) and re-raise
         any other Exception -> ERROR file.failed (error_type = the exception class name) and re-raise
    Return {"files": <count>, "statuses": [<status per file>]}.
    Decorate the handler with Powertools' inject_lambda_context(clear_state=True) so every line carries
    cold_start and memory_limit_mb, and no key leaks from one invocation into the next.
    """

    statuses = []
    for rec in event.get("Records", []):
        bucket = rec["s3"]["bucket"]["name"]
        key = unquote_plus(rec["s3"]["object"]["key"])
        try:
            head = s3.head_object(Bucket=bucket, Key=key)
        except ClientError:
            head = {}                      # the object may be gone: process_object reports it as "missing"
        cid = head.get("Metadata", {}).get("correlation-id", "")
        minted = not CID_OK.match(cid)
        if minted:
            cid = "m4-" + context.aws_request_id[:12]
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("metadata.missing", extra={"bucket": bucket, "key": key})
        size = {"bytes": head["ContentLength"]} if "ContentLength" in head else {}
        logger.info("file.received", extra={"boundary": "s3->lambda", "bucket": bucket, "key": key, **size})
        try:
            statuses.append(process_object(s3, CFG, _rules(), bucket, key, cid, logger)["status"])
        except RecoverableError as e:
            logger.error("file.retry", extra={"bucket": bucket, "key": key, "error_type": "RecoverableError",
                                              "error_code": getattr(e, "error_code", "unknown")})
            raise
        except Exception as e:             # logged with the class name only, then re-raised for retry and the DLQ
            code = e.response.get("Error", {}).get("Code") if isinstance(e, ClientError) else None
            extra = {"bucket": bucket, "key": key, "error_type": type(e).__name__}
            logger.error("file.failed", extra={**extra, "error_code": code} if code else extra)
            raise
    return {"files": len(statuses), "statuses": statuses}
