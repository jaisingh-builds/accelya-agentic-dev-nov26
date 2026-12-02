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
import secrets

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

import archive
import contract
from config import load_config
from contract import UnsupportedSchemaVersion, load_validator
from log import build_logger

CFG = load_config()
logger = build_logger(service=CFG.service, learner_id=CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = load_validator(CFG.schema_path)

_BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
_CID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _extract_correlation_id(record):
    """Return (cid, minted) where minted=True means we generated it."""
    attrs = record.get("messageAttributes", {})
    cid = attrs.get("correlation_id", {}).get("stringValue", "").strip()
    if cid and _CID_RE.match(cid):
        return cid, False
    return "m6-" + secrets.token_hex(6), True


def _process_record(record, cid):
    """Process one SQS record: validate, check version, log outcome."""
    logger.set_correlation_id(cid)

    evt, error_code = contract.validate(record["body"], VALIDATE)
    if error_code is not None:
        logger.warning(
            "event.rejected",
            extra={
                "boundary": _BOUNDARY,
                "message_id": record["messageId"],
                "error_code": error_code,
            },
        )
        return  # DATA problem — do not raise, do not retry

    try:
        contract.check_version(evt, CFG.accepted_versions)
    except UnsupportedSchemaVersion as exc:
        logger.error(
            "event.unsupported_version",
            extra={
                "boundary": _BOUNDARY,
                "message_id": record["messageId"],
                "error_type": type(exc).__name__,
                "error_code": str(exc),
            },
        )
        raise

    logger.info(
        "event.accepted",
        extra={
            "boundary": _BOUNDARY,
            "event_id": evt["event_id"],
            "event_type": evt["event_type"],
            "pnr": evt["pnr"],
            "ticket_number": evt["ticket_number"],
            "message_id": record["messageId"],
        },
    )


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]

    # --- Step 1: resolve correlation_ids and build archive lines (BEFORE any logic) ---
    cid_map = {}   # messageId -> correlation_id
    minted_map = {}  # messageId -> bool (was minted)
    lines = []
    for rec in records:
        cid, minted = _extract_correlation_id(rec)
        cid_map[rec["messageId"]] = cid
        minted_map[rec["messageId"]] = minted
        lines.append(archive.archive_line(rec, cid))

    # Use the first record's correlation_id for the batch-level logs
    batch_cid = cid_map[records[0]["messageId"]]
    logger.set_correlation_id(batch_cid)

    # --- Step 2: archive the whole raw batch ---
    try:
        count = archive.archive_batch(firehose, CFG.archive_stream, lines)
        logger.info(
            "batch.archived",
            extra={"boundary": _BOUNDARY, "record_count": count},
        )
    except archive.ArchiveError as exc:
        logger.error(
            "batch.archive_failed",
            extra={
                "boundary": _BOUNDARY,
                "error_type": type(exc).__name__,
                "record_count": len(lines),
            },
        )
        raise

    # --- Step 3: process each record with partial-batch failure support ---
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False

    def record_handler(record):
        mid = record["messageId"]
        cid = cid_map[mid]
        if minted_map[mid]:
            logger.set_correlation_id(cid)
            logger.warning(
                "correlation_id.missing",
                extra={"boundary": _BOUNDARY, "message_id": mid},
            )
        _process_record(record, cid)

    return process_partial_response(
        event=event,
        record_handler=record_handler,
        processor=processor,
        context=context,
    )
