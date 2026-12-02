"""Lambda entry point for the refund-events FIFO queue (Module 6)."""
import secrets

import boto3
from aws_lambda_powertools.utilities.batch import (
    SqsFifoPartialProcessor,
    process_partial_response,
)

from archive import archive_batch, archive_line
from config import load_config
from contract import UnsupportedSchemaVersion, check_version, load_validator, validate
from log import build_logger

CFG = load_config()
logger = build_logger(service=CFG.service, learner_id=CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = load_validator(CFG.schema_path)

processor = SqsFifoPartialProcessor(skip_group_on_error=True)
processor.raise_on_entire_batch_failure = False

_BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
_batch_cids = {}
_minted_mids = set()


def _extract_cid(record):
    attrs = record.get("messageAttributes", {})
    cid_attr = attrs.get("correlation_id", {})
    cid = cid_attr.get("stringValue")
    if cid:
        return cid, False
    return "m6-" + secrets.token_hex(6), True


def _process_record(record):
    mid = record["messageId"]
    cid = _batch_cids[mid]
    logger.append_keys(correlation_id=cid)

    if mid in _minted_mids:
        logger.warning("correlation_id.missing",
                        message_id=mid, boundary=_BOUNDARY)

    body = record["body"]
    event, error_code = validate(body, VALIDATE)

    if error_code:
        logger.warning("event.rejected",
                        error_code=error_code, message_id=mid,
                        boundary=_BOUNDARY)
        return

    try:
        check_version(event, CFG.accepted_versions)
    except UnsupportedSchemaVersion as exc:
        logger.error("event.unsupported_version",
                      error_type="UnsupportedSchemaVersion",
                      error_code=str(exc), message_id=mid,
                      boundary=_BOUNDARY)
        raise

    logger.info("event.accepted",
                 event_id=event["event_id"],
                 event_type=event["event_type"],
                 pnr=event["pnr"],
                 ticket_number=event["ticket_number"],
                 message_id=mid,
                 boundary=_BOUNDARY)


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]

    _batch_cids.clear()
    _minted_mids.clear()
    for rec in records:
        cid, minted = _extract_cid(rec)
        _batch_cids[rec["messageId"]] = cid
        if minted:
            _minted_mids.add(rec["messageId"])

    logger.append_keys(correlation_id=_batch_cids[records[0]["messageId"]])

    lines = [archive_line(rec, _batch_cids[rec["messageId"]]) for rec in records]
    try:
        archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as exc:
        logger.error("batch.archive_failed",
                      error_type=type(exc).__name__,
                      record_count=len(records),
                      boundary=_BOUNDARY)
        raise

    logger.info("batch.archived",
                 record_count=len(records), boundary=_BOUNDARY)

    return process_partial_response(event, _process_record, processor, context)
