"""Lambda entry point for the refund-events FIFO queue (Module 6, Lab 3).

Per batch: archive every raw record to Firehose first, then process records one by one with
SqsFifoPartialProcessor (skip_group_on_error=True), so a failing record holds back only the rest of its PNR.
Malformed event = data problem (log, don't raise). Unsupported schema_version = deployment problem (log, raise).
"""
import re
import uuid

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response
from botocore.exceptions import BotoCoreError, ClientError

import archive
import contract
from config import load_config
from log import build_logger

BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")     # docs/logging-contract.json value_rules.correlation_id

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = contract.load_validator(CFG.schema_path)


def _correlation_id(raw):
    """From messageAttributes.correlation_id only (never the body). Returns (cid, minted)."""
    attr = (raw.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CID_PATTERN.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def _record_handler(cids):
    def handle(record):
        cid = cids[record.message_id]
        logger.set_correlation_id(cid)
        event, error_code = contract.validate(record.body, VALIDATE)
        if event is None:
            logger.warning("event.rejected", extra={"boundary": BOUNDARY, "message_id": record.message_id,
                                                    "error_code": error_code})
            return
        try:
            contract.check_version(event, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion as e:
            logger.error("event.unsupported_version", extra={"boundary": BOUNDARY, "message_id": record.message_id,
                                                             "event_id": event["event_id"], "pnr": event["pnr"],
                                                             "error_type": type(e).__name__,
                                                             "error_code": event["schema_version"]})
            raise
        logger.info("event.accepted", extra={"boundary": BOUNDARY, "event_id": event["event_id"],
                                             "event_type": event["event_type"], "pnr": event["pnr"],
                                             "ticket_number": event["ticket_number"],
                                             "message_id": record.message_id})
    return handle


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids, lines = {}, []
    for raw in records:
        cid, minted = _correlation_id(raw)
        cids[raw["messageId"]] = cid
        lines.append(archive.archive_line(raw, cid))
        if minted:
            logger.set_correlation_id(cid)
            logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY, "message_id": raw["messageId"]})
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]])     # batch-level lines carry the first record's id

    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except (archive.ArchiveError, BotoCoreError, ClientError) as e:
        logger.error("batch.archive_failed", extra={"boundary": BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": BOUNDARY, "record_count": len(records)})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=_record_handler(cids),
                                    processor=processor, context=context)
