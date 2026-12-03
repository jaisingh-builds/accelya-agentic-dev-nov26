"""Lambda entry point for the refund-events FIFO queue (Module 6, hops 4-5 of docs/REFERENCE_ARCHITECTURE.md).

Per batch:  archive EVERY raw record to Firehose first (archive.archive_batch). If that fails, log
            batch.archive_failed and re-raise: nothing has been processed, so SQS retrying the whole batch is safe.
Per record: correlation_id from messageAttributes.correlation_id (never from the body), else mint m6-<12 hex>.
            malformed event            -> event.rejected (WARNING), not retried: retrying won't fix the data
            unsupported schema_version -> event.unsupported_version (ERROR), raised: retried, then the DLQ
            otherwise                  -> event.accepted
FIFO partial batch: a raising record fails itself and every later record of the same PNR (message group);
other PNRs in the batch carry on.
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

RECORD_BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
ARCHIVE_BOUNDARY = "lambda(refund_consumer)->firehose(refund_archive)"
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")     # docs/logging-contract.json value_rules.correlation_id


def correlation_of(record):
    """(correlation_id, minted?) from the SQS message attribute only. Missing or invalid -> a fresh m6- id."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CID_PATTERN.match(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def archive_records(records, cids):
    lines = [archive.archive_line(r, cids[r["messageId"]]) for r in records]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except (archive.ArchiveError, ClientError, BotoCoreError) as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(records)})


def make_record_handler(cids, minted):
    def process(record):
        raw = record.raw_event
        mid = raw["messageId"]
        logger.set_correlation_id(cids[mid])
        if mid in minted:
            logger.warning("correlation_id.missing", extra={"boundary": RECORD_BOUNDARY, "message_id": mid})
        event, error_code = contract.validate(raw["body"], VALIDATE)
        if event is None:
            logger.warning("event.rejected", extra={"boundary": RECORD_BOUNDARY, "message_id": mid,
                                                    "error_type": "InvalidEvent", "error_code": error_code})
            return
        try:
            contract.check_version(event, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion:
            logger.error("event.unsupported_version", extra={"boundary": RECORD_BOUNDARY, "message_id": mid,
                                                             "event_id": event["event_id"], "pnr": event["pnr"],
                                                             "error_type": "UnsupportedSchemaVersion",
                                                             "error_code": event["schema_version"]})
            raise
        logger.info("event.accepted", extra={"boundary": RECORD_BOUNDARY, "message_id": mid,
                                             "event_id": event["event_id"], "event_type": event["event_type"],
                                             "pnr": event["pnr"], "ticket_number": event["ticket_number"]})
    return process


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids, minted = {}, set()
    for r in records:
        cid, was_minted = correlation_of(r)
        cids[r["messageId"]] = cid
        if was_minted:
            minted.add(r["messageId"])
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]])    # batch lines carry the first record's id
    archive_records(records, cids)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=make_record_handler(cids, minted),
                                    processor=processor, context=context)
