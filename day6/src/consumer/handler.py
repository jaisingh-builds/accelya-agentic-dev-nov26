"""Lambda entry point for the refund-events FIFO queue (Module 6).

Per batch: archive every raw record to Firehose first (archive.py), then process record by record with
SqsFifoPartialProcessor(skip_group_on_error=True): one failing record returns itself and the rest of its PNR group,
other PNRs carry on.
Per record: correlation_id from the SQS message attribute (never the body), minted m6-<12 hex> if missing.
  malformed event          -> DATA problem: event.rejected (WARNING), not retried
  unsupported schema 1.x   -> DEPLOYMENT problem: event.unsupported_version (ERROR), raised -> retried -> DLQ
  otherwise                -> event.accepted
"""
import re
import uuid

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

import archive
import contract
from config import load_config
from log import build_logger

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = contract.load_validator(CFG.schema_path)

BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
ARCHIVE_BOUNDARY = "lambda(refund_consumer)->firehose(archive)"
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json value_rules.correlation_id


def correlation_id_of(record):
    """(correlation_id, minted?) from messageAttributes.correlation_id.stringValue only."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CID_PATTERN.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def process_record(raw, cid, minted):
    mid = raw["messageId"]
    logger.set_correlation_id(cid)
    if minted:
        logger.warning("correlation_id.missing", extra={"message_id": mid, "boundary": BOUNDARY})

    event, error_code = contract.validate(raw["body"], VALIDATE)
    if event is None:
        logger.warning("event.rejected", extra={"message_id": mid, "error_code": error_code, "boundary": BOUNDARY})
        return

    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion:
        logger.error("event.unsupported_version", extra={
            "message_id": mid, "event_id": event["event_id"], "pnr": event["pnr"],
            "error_type": "UnsupportedSchemaVersion", "error_code": event["schema_version"], "boundary": BOUNDARY})
        raise

    logger.info("event.accepted", extra={
        "event_id": event["event_id"], "event_type": event["event_type"], "pnr": event["pnr"],
        "ticket_number": event["ticket_number"], "message_id": mid, "boundary": BOUNDARY})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {r["messageId"]: correlation_id_of(r) for r in records}
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]][0])   # batch-level lines carry the first record's id

    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except archive.ArchiveError:
        logger.error("batch.archive_failed", extra={"error_type": "ArchiveError", "record_count": len(records),
                                                    "boundary": ARCHIVE_BOUNDARY})
        raise
    logger.info("batch.archived", extra={"record_count": len(records), "boundary": ARCHIVE_BOUNDARY})

    def record_handler(record):
        raw = record.raw_event
        cid, minted = cids[raw["messageId"]]
        process_record(raw, cid, minted)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
