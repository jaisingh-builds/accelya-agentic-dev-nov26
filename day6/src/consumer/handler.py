"""Lambda entry point for the refund-events FIFO queue (Module 6).

Per batch:  archive EVERY raw record to Firehose first; if that fails, log batch.archive_failed and re-raise.
Per record: correlation_id from the SQS message attribute (never the body), else mint m6-<12 hex> and warn;
            a malformed event is a DATA problem -> event.rejected, no raise (retrying cannot fix it);
            an unsupported schema_version is a DEPLOYMENT problem -> event.unsupported_version, raise, so the record
            is retried and can reach the DLQ to be redriven after the fix;
            otherwise event.accepted.
Partial batch: SqsFifoPartialProcessor(skip_group_on_error=True): a failed record returns itself and the rest of its
            PNR (message group), and nothing else.
Logs carry identifiers only: never a fare, a name, an email or the body.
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

CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")            # docs/logging-contract.json: correlation_id
BOUNDARY_IN = "sqs(refund_events)->lambda(refund_consumer)"
BOUNDARY_ARCHIVE = "lambda(refund_consumer)->firehose(refund_archive)"


def _correlation_id(record):
    """(correlation_id, minted). From messageAttributes.correlation_id.stringValue; a missing or invalid value is
    replaced by a minted m6-<12 hex> id. Pure: logging happens later, after the archive."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CID_PATTERN.match(cid):
        return cid, False
    return "m6-" + uuid.uuid4().hex[:12], True


def handler_for_record(cids):
    """The per-record function, closed over this invocation's {message_id: (correlation_id, minted)}."""

    def process(record):
        cid, minted = cids[record.message_id]
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("correlation_id.missing", extra={"message_id": record.message_id})

        event, error_code = contract.validate(record.body, VALIDATE)
        if event is None:
            # data problem: log the reason code only (never the body), do not raise
            logger.warning("event.rejected", extra={"message_id": record.message_id, "error_code": error_code})
            return

        ids = {"event_id": event["event_id"], "event_type": event["event_type"], "pnr": event["pnr"],
               "ticket_number": event["ticket_number"], "message_id": record.message_id}
        try:
            contract.check_version(event, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion as exc:
            # deployment problem: log, then raise so this record (and the rest of its PNR) is retried
            logger.error("event.unsupported_version",
                         extra={**ids, "error_type": type(exc).__name__, "error_code": event["schema_version"]})
            raise
        logger.info("event.accepted", extra={**ids, "boundary": BOUNDARY_IN})

    return process


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {r["messageId"]: _correlation_id(r) for r in records}

    # 1. archive EVERY raw record before any other logic (valid or not), so a replay can rebuild any decision
    batch_cid = next((cids[r["messageId"]][0] for r in records), "m6-" + uuid.uuid4().hex[:12])
    logger.set_correlation_id(batch_cid)               # batch-level lines carry the first record's id
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream,
                                  [archive.archive_line(r, cids[r["messageId"]][0]) for r in records])
    except Exception as exc:
        logger.error("batch.archive_failed",
                     extra={"error_type": type(exc).__name__, "record_count": len(records), "boundary": BOUNDARY_ARCHIVE})
        raise
    logger.info("batch.archived", extra={"record_count": n, "boundary": BOUNDARY_ARCHIVE})

    # 2. per record, FIFO-aware: one failure holds back only its own PNR (message group)
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)     # new per invocation: no state carried over
    processor.raise_on_entire_batch_failure = False                   # return the failures even if every record failed
    return process_partial_response(event=event, record_handler=handler_for_record(cids),
                                    processor=processor, context=context)
