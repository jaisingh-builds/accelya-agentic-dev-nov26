"""Lambda entry point for the refund-events FIFO queue (Module 6, hops 3 and 5a of the reference architecture).

Per batch: archive every raw record first, then process record by record. A malformed event is a data problem
(logged, not retried); an unsupported schema_version is a deployment problem (logged, raised, retried, DLQ).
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
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")


def _correlation_id(record):
    """From the SQS message attribute, never from the body. Returns (id, minted)."""
    attr = record.get("messageAttributes", {}).get("correlation_id", {})
    value = attr.get("stringValue")
    if isinstance(value, str) and CID_PATTERN.match(value):
        return value, False
    return "m6-" + uuid.uuid4().hex[:12], True


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {}
    for rec in records:
        cids[rec["messageId"]] = _correlation_id(rec)

    # The batch lines carry the first record's correlation id (the batch has no id of its own).
    logger.set_correlation_id(next(iter(cids.values()))[0] if cids else "m6-" + uuid.uuid4().hex[:12])

    # 1. archive the raw batch before any other logic
    try:
        lines = [archive.archive_line(rec, cids[rec["messageId"]][0]) for rec in records]
        count = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as err:
        logger.error("batch.archive_failed", error_type=type(err).__name__, record_count=len(records))
        raise
    logger.info("batch.archived", record_count=count)

    # 2. per-record processing, FIFO-safe: a failed record blocks the rest of its PNR (message group) only
    def process_record(record):
        cid, minted = cids[record.message_id]
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("correlation_id.missing", message_id=record.message_id)
        ev, error_code = contract.validate(record.body, VALIDATE)
        if error_code:
            logger.warning("event.rejected", message_id=record.message_id, error_code=error_code)
            return
        try:
            contract.check_version(ev, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion as err:
            logger.error("event.unsupported_version", message_id=record.message_id, event_id=ev["event_id"],
                         pnr=ev["pnr"], error_type=type(err).__name__, error_code=ev["schema_version"])
            raise
        logger.info("event.accepted", event_id=ev["event_id"], event_type=ev["event_type"], pnr=ev["pnr"],
                    ticket_number=ev["ticket_number"], message_id=record.message_id, boundary=BOUNDARY)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=process_record, processor=processor,
                                    context=context)
