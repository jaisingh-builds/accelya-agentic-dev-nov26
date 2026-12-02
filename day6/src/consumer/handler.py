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

import archive
import contract
from config import load_config
from log import build_logger

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = contract.load_validator(CFG.schema_path)
CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")      # docs/logging-contract.json, correlation_id
BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
_cids = {}            # messageId -> (correlation_id, minted) for the batch being processed


def _correlation_id(raw):
    """(cid, minted). From the SQS message attribute only - never from the body."""
    cid = ((raw.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue") or ""
    if CID_OK.fullmatch(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def _record_handler(record):
    """Powertools calls this as record_handler(record=SQSRecord)."""
    cid, minted = _cids[record.message_id]
    logger.set_correlation_id(cid)
    ids = {"boundary": BOUNDARY, "message_id": record.message_id}
    if minted:
        logger.warning("correlation_id.missing", extra=ids)
    event, error_code = contract.validate(record.body, VALIDATE)
    if event is None:
        logger.warning("event.rejected", extra={**ids, "error_code": error_code})
        return
    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion:
        logger.error("event.unsupported_version", extra={**ids, "event_id": event["event_id"],
                     "error_type": "UnsupportedSchemaVersion", "error_code": event["schema_version"]})
        raise
    logger.info("event.accepted", extra={**ids, "event_id": event["event_id"], "event_type": event["event_type"],
                                         "pnr": event["pnr"], "ticket_number": event["ticket_number"]})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    _cids.clear()
    _cids.update({r["messageId"]: _correlation_id(r) for r in records})
    if records:
        logger.set_correlation_id(_cids[records[0]["messageId"]][0])
    lines = [archive.archive_line(r, _cids[r["messageId"]][0]) for r in records]
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as e:
        logger.error("batch.archive_failed", extra={"boundary": "lambda(refund_consumer)->firehose(refund_archive)",
                                                    "error_type": type(e).__name__, "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": "lambda(refund_consumer)->firehose(refund_archive)",
                                         "record_count": n})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=_record_handler, processor=processor, context=context)
