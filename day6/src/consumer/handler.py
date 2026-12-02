"""Lambda entry point for the refund-events FIFO queue (Module 6). Lab 3: you write this with your assistant.

Prompt: day6/prompts/m6-prompts.md, Part B. Contract for the file:
  - module-level: CFG = load_config(); logger = build_logger(...); firehose = boto3.client("firehose");
                  VALIDATE = load_validator(CFG.schema_path)
  - handler(event, context), decorated with @logger.inject_lambda_context(clear_state=True)
  - per batch:  archive EVERY raw record with archive.archive_batch BEFORE any other logic; if it raises, log
                batch.archive_failed (ERROR, error_type) and re-raise
  - per record: correlation_id from messageAttributes.correlation_id (never from the body), else mint m6-...
                and log correlation_id.missing (WARNING)
                contract.validate -> malformed: log event.rejected (WARNING, error_code), do NOT raise
                contract.check_version -> unsupported: log event.unsupported_version (ERROR) and RAISE
                otherwise log event.accepted with event_id, event_type, pnr, ticket_number, message_id
  - partial batch: SqsFifoPartialProcessor(skip_group_on_error=True) + process_partial_response, with the processor's
                raise_on_entire_batch_failure set to False (return the failures even when every record failed)
Tests: python3 day6/tests/run_tests.py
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

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = contract.load_validator(CFG.schema_path)

BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
ARCHIVE_BOUNDARY = "lambda(refund_consumer)->firehose(refund_archive)"
CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json value_rules.correlation_id


def correlation_id(record):
    """(correlation_id, minted). Only from the message attribute; the body is never trusted for it."""
    value = (record.get("messageAttributes") or {}).get("correlation_id", {}).get("stringValue")
    if isinstance(value, str) and CORRELATION_ID.match(value):
        return value, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def process_record(record, cid, minted):
    logger.set_correlation_id(cid)
    if minted:
        logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY, "message_id": record.message_id})
    event, error_code = contract.validate(record.body, VALIDATE)
    if error_code:
        logger.warning("event.rejected", extra={"boundary": BOUNDARY, "message_id": record.message_id,
                                                "error_code": error_code})
        return
    ids = {"event_id": event["event_id"], "event_type": event["event_type"], "pnr": event["pnr"],
           "ticket_number": event["ticket_number"], "message_id": record.message_id}
    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion as exc:
        logger.error("event.unsupported_version", extra={"boundary": BOUNDARY, **ids, "error_type": type(exc).__name__,
                                                         "error_code": event["schema_version"]})
        raise
    logger.info("event.accepted", extra={"boundary": BOUNDARY, **ids})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {r["messageId"]: correlation_id(r) for r in records}
    logger.set_correlation_id(cids[records[0]["messageId"]][0] if records else f"m6-{uuid.uuid4().hex[:12]}")

    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]
    try:
        archived = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except (archive.ArchiveError, ClientError, BotoCoreError) as exc:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(exc).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": archived})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(
        event=event,
        record_handler=lambda record: process_record(record, *cids[record.message_id]),
        processor=processor,
        context=context,
    )
