"""Lambda entry point for the refund-events FIFO queue (Module 6).

Per batch: archive EVERY raw record to Firehose before any other logic (reference architecture step 5a).
Per record: correlation_id from the message attribute (never the body), then
  contract.validate      -> malformed = DATA problem: log event.rejected, don't raise (a retry can't fix it)
  contract.check_version -> unsupported = DEPLOYMENT problem: log event.unsupported_version and raise, so the
                            record (and the rest of its PNR) is retried and can reach the DLQ
  otherwise              -> log event.accepted with identifiers only.
SqsFifoPartialProcessor(skip_group_on_error=True): a failing record returns itself and the later records of the
SAME message group (PNR); other PNRs in the batch carry on.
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
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")     # docs/logging-contract.json value rule


def _correlation_id(raw):
    """(correlation_id, minted?) from messageAttributes.correlation_id.stringValue, else a new m6-... id."""
    attr = (raw.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CID_PATTERN.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    raw_records = event.get("Records", [])
    cids = {r["messageId"]: _correlation_id(r) for r in raw_records}
    if cids:
        logger.set_correlation_id(next(iter(cids.values()))[0])   # batch-level lines carry the first record's id

    try:
        lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in raw_records]
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as e:  # noqa: BLE001 - any failure here means nothing may be processed: log, then re-raise
        logger.error("batch.archive_failed", extra={"error_type": type(e).__name__, "record_count": len(raw_records)})
        raise
    logger.info("batch.archived", extra={"record_count": len(raw_records)})

    def record_handler(record):
        cid, minted = cids[record.message_id]
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("correlation_id.missing", extra={"boundary": BOUNDARY, "message_id": record.message_id})

        evt, error_code = contract.validate(record.body, VALIDATE)
        if evt is None:
            logger.warning("event.rejected", extra={"boundary": BOUNDARY, "message_id": record.message_id,
                                                    "error_code": error_code})
            return

        try:
            contract.check_version(evt, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion:
            logger.error("event.unsupported_version", extra={
                "boundary": BOUNDARY, "message_id": record.message_id, "event_id": evt["event_id"],
                "error_type": "UnsupportedSchemaVersion", "error_code": evt["schema_version"]})
            raise

        logger.info("event.accepted", extra={
            "boundary": BOUNDARY, "event_id": evt["event_id"], "event_type": evt["event_type"],
            "pnr": evt["pnr"], "ticket_number": evt["ticket_number"], "message_id": record.message_id})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False   # return the failures even when every record failed
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
