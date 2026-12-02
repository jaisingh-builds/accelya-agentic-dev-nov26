"""Lambda entry point for the refund-events FIFO queue (Module 6, Lab 3).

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
import functools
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

BOUNDARY_IN = "sqs(refund_events)->lambda(refund_consumer)"
BOUNDARY_ARCHIVE = "lambda(refund_consumer)->firehose(refund_archive)"
CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json value_rules.correlation_id


def resolve_correlation_id(record):
    """(correlation_id, minted). Only the message attribute counts; the body is never read for it."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CORRELATION_ID.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def archive_raw(records, cids):
    """Step 5a: every raw record goes to Firehose before any record logic. Raises if any entry is not archived."""
    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except archive.ArchiveError as e:
        logger.error("batch.archive_failed", extra={"boundary": BOUNDARY_ARCHIVE, "error_type": type(e).__name__,
                                                    "record_count": len(lines)})
        raise
    logger.info("batch.archived", extra={"boundary": BOUNDARY_ARCHIVE, "record_count": n})


def process_record(record, cids):
    """One record. Returns nothing; raises only for a deployment problem (unsupported schema_version)."""
    message_id = record.message_id
    cid, minted = cids[message_id]
    logger.set_correlation_id(cid)
    if minted:
        logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY_IN, "message_id": message_id})

    event, error_code = contract.validate(record.body, VALIDATE)
    if event is None:
        # Data problem: retrying the same bytes cannot fix it, so it is not returned as a failure.
        logger.warning("event.rejected", extra={"boundary": BOUNDARY_IN, "message_id": message_id,
                                                "error_code": error_code})
        return

    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion as e:
        # Deployment problem: raise so the record is retried and, if the config is not fixed, reaches the DLQ.
        logger.error("event.unsupported_version", extra={"boundary": BOUNDARY_IN, "message_id": message_id,
                                                         "error_type": type(e).__name__,
                                                         "error_code": event["schema_version"]})
        raise

    logger.info("event.accepted", extra={"boundary": BOUNDARY_IN, "message_id": message_id,
                                         "event_id": event["event_id"], "event_type": event["event_type"],
                                         "pnr": event["pnr"], "ticket_number": event["ticket_number"]})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records") or []
    if not records:
        return {"batchItemFailures": []}

    cids = {r["messageId"]: resolve_correlation_id(r) for r in records}
    logger.set_correlation_id(cids[records[0]["messageId"]][0])   # batch-level lines carry the first record's id
    archive_raw(records, cids)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    # Powertools calls the record handler as handler(record=...), so the bound argument must be named record.
    return process_partial_response(event=event, record_handler=functools.partial(process_record, cids=cids),
                                    processor=processor, context=context)
