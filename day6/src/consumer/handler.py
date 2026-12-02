"""Lambda entry point for the refund-events FIFO queue (Module 6, Lab 3).

Per batch:  archive EVERY raw record to Firehose before any other logic; if that fails, log batch.archive_failed
            and re-raise so the whole batch returns to the queue (nothing has been processed yet, so it is safe).
Per record: correlation_id from the SQS message attribute (never the body), else mint m6-<12 hex>.
            malformed event       -> DATA problem: log event.rejected (WARNING), do not raise (a retry won't fix it)
            unsupported version   -> DEPLOYMENT problem: log event.unsupported_version (ERROR) and raise, so the
                                     record is retried and, if nothing changes, lands on the DLQ for a redrive
            otherwise             -> log event.accepted
Partial batch: SqsFifoPartialProcessor(skip_group_on_error=True): a failed record also returns the rest of ITS pnr
            (message group) so order within a pnr holds; other pnrs in the batch carry on.
Logging: identifiers and counts only (docs/logging-contract.json). Never the body, a fare, a name or an email.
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

RECORD_BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
ARCHIVE_BOUNDARY = "lambda(refund_consumer)->firehose(refund_archive)"
_CID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")          # correlation_id rule in docs/logging-contract.json


def _correlation_id(raw):
    """(correlation_id, minted?) from messageAttributes.correlation_id.stringValue. Never read from the body."""
    attr = (raw.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and _CID.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def _archive(records, cids):
    """Step 5a: one PutRecordBatch with every raw record, before any record logic."""
    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as e:  # any failure here returns the whole batch: nothing has been processed yet
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": n})


def _make_record_handler(cids):
    def record_handler(record):
        cid, minted = cids[record.message_id]
        logger.set_correlation_id(cid)
        ids = {"boundary": RECORD_BOUNDARY, "message_id": record.message_id}
        if minted:
            logger.warning("correlation_id.missing", extra=ids)

        event, error_code = contract.validate(record.body, VALIDATE)
        if event is None:
            logger.warning("event.rejected", extra={**ids, "error_code": error_code})
            return

        ids.update(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                   ticket_number=event["ticket_number"])
        try:
            contract.check_version(event, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion:
            logger.error("event.unsupported_version", extra={**ids, "error_type": "UnsupportedSchemaVersion",
                                                             "error_code": event["schema_version"]})
            raise

        logger.info("event.accepted", extra=ids)

    return record_handler


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records") or []
    cids = {r["messageId"]: _correlation_id(r) for r in records}
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]][0])   # batch-level lines carry the first record's id
    _archive(records, cids)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False                   # return the failures even if every record failed
    return process_partial_response(event=event, record_handler=_make_record_handler(cids),
                                    processor=processor, context=context)
