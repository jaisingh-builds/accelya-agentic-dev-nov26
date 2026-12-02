"""Lambda entry point for the refund-events FIFO queue (Module 6).

Hops 4->5 of the reference architecture: sqs(refund_events)->lambda(refund_consumer).
Per batch: archive every raw record first (step 5a), then process records with a FIFO partial-batch processor.
A malformed event is a data problem (logged, not retried); an unsupported schema_version is a deployment problem
(logged and raised, so the record and the rest of its PNR are retried and can reach the DLQ).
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
CORRELATION_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json value_rules

_cids = {}   # messageId -> (correlation_id, was_missing) for the batch in flight


def _mint():
    return f"m6-{uuid.uuid4().hex[:12]}"


def _correlation_id(record):
    """From the SQS message attribute only (never the body). Returns (id, was_missing)."""
    value = record.get("messageAttributes", {}).get("correlation_id", {}).get("stringValue")
    if isinstance(value, str) and CORRELATION_PATTERN.match(value):
        return value, False
    return _mint(), True


def record_handler(record):
    cid, missing = _cids[record.message_id]
    logger.append_keys(correlation_id=cid)
    if missing:
        logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY, "message_id": record.message_id})

    event, error_code = contract.validate(record.body, VALIDATE)
    if error_code:
        logger.warning("event.rejected", extra={"boundary": BOUNDARY, "message_id": record.message_id,
                                                "error_code": error_code})
        return

    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion as exc:
        logger.error("event.unsupported_version", extra={
            "boundary": BOUNDARY, "message_id": record.message_id, "event_id": event["event_id"],
            "pnr": event["pnr"], "error_type": type(exc).__name__, "error_code": event["schema_version"]})
        raise

    logger.info("event.accepted", extra={
        "boundary": BOUNDARY, "event_id": event["event_id"], "event_type": event["event_type"],
        "pnr": event["pnr"], "ticket_number": event["ticket_number"], "message_id": record.message_id})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]
    _cids.clear()
    for rec in records:
        _cids[rec["messageId"]] = _correlation_id(rec)

    # batch-level lines carry the first record's correlation id (an empty batch gets a minted one)
    logger.append_keys(correlation_id=_cids[records[0]["messageId"]][0] if records else _mint())
    try:
        archive.archive_batch(firehose, CFG.archive_stream,
                              [archive.archive_line(r, _cids[r["messageId"]][0]) for r in records])
    except Exception as exc:                            # any failure: nothing was processed, the batch is retried
        logger.error("batch.archive_failed", extra={"boundary": BOUNDARY, "error_type": type(exc).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": BOUNDARY, "record_count": len(records)})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
