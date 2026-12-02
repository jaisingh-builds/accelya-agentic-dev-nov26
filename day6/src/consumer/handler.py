"""Lambda entry point for the refund-events FIFO queue (Module 6, Lab 3).

Hop: sqs(refund_events) -> lambda(refund_consumer), plus the raw archive to Firehose (step 5a).
  - archive EVERY raw record with archive.archive_batch BEFORE any other logic; on failure log
    batch.archive_failed (ERROR) and re-raise, so the whole batch returns to the queue untouched
  - correlation_id from messageAttributes.correlation_id only (never the body); missing/invalid -> mint m6-<12 hex>
  - malformed event = DATA problem: log event.rejected (WARNING), don't raise (a retry can't fix it)
  - unsupported schema_version = DEPLOYMENT problem: log event.unsupported_version (ERROR) and raise,
    so the record is retried and can reach the DLQ, to be redriven after the config fix
  - FIFO partial batch: a failed record fails the rest of its PNR's group in this batch; other PNRs carry on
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
_CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")   # docs/logging-contract.json, correlation_id


def _correlation_id(raw):
    """(correlation_id, minted?) from the message attribute only. The body is untrusted payload."""
    attr = (raw.get("messageAttributes") or {}).get("correlation_id") or {}
    value = attr.get("stringValue")
    if isinstance(value, str) and _CID_PATTERN.match(value):
        return value, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def _archive(raws, cids):
    lines = [archive.archive_line(r, cids[r["messageId"]]) for r in raws]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except (archive.ArchiveError, ClientError, BotoCoreError) as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(raws)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(raws)})


def _process(record, cids, minted):
    """One SQS record. Returns normally for accepted AND rejected events; raises only for a deployment problem."""
    mid = record.message_id
    logger.set_correlation_id(cids[mid])
    if mid in minted:
        logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY, "message_id": mid})

    event, error_code = contract.validate(record.body, VALIDATE)
    if event is None:
        logger.warning("event.rejected", extra={"boundary": BOUNDARY, "message_id": mid, "error_code": error_code})
        return None

    try:
        contract.check_version(event, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion as e:
        logger.error("event.unsupported_version", extra={"boundary": BOUNDARY, "message_id": mid,
                                                         "event_id": event["event_id"], "pnr": event["pnr"],
                                                         "error_type": type(e).__name__,
                                                         "error_code": event["schema_version"]})
        raise

    logger.info("event.accepted", extra={"boundary": BOUNDARY, "message_id": mid, "event_id": event["event_id"],
                                         "event_type": event["event_type"], "pnr": event["pnr"],
                                         "ticket_number": event["ticket_number"]})
    return event["event_id"]


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    raws = event.get("Records", [])
    cids, minted = {}, set()
    for r in raws:
        cids[r["messageId"]], was_minted = _correlation_id(r)
        if was_minted:
            minted.add(r["messageId"])
    if raws:
        logger.set_correlation_id(cids[raws[0]["messageId"]])   # batch-level lines carry the first record's id

    _archive(raws, cids)                                          # step 5a: before ANY record logic

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False               # return failures even if every record failed
    return process_partial_response(event=event, record_handler=lambda record: _process(record, cids, minted),
                                    processor=processor, context=context)
