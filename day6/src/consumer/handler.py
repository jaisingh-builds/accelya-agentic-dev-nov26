"""Lambda entry point for the refund-events FIFO queue (Module 6).

Archive every raw record before any logic (replay source of truth), take correlation_id from
messageAttributes (never the body), treat malformed payloads as data problems (warn + drop) and
unsupported schema_version as a deployment problem (raise -> retry -> DLQ). FIFO partial batch:
a failed record fails the rest of its message group only.
"""
import re
import uuid

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

import archive
import contract
from config import load_config
from contract import load_validator
from log import build_logger

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = load_validator(CFG.schema_path)

CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
PROCESSOR = SqsFifoPartialProcessor(skip_group_on_error=True)
PROCESSOR.raise_on_entire_batch_failure = False

_CIDS = {}       # messageId -> (correlation_id, minted); rebuilt per invocation


def _correlation_id(record):
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if cid and CID_OK.fullmatch(cid):
        return cid, False
    return f"m6-{uuid.uuid4().hex[:12]}", True


def _process_record(record):
    cid, minted = _CIDS[record["messageId"]]
    logger.set_correlation_id(cid)
    if minted:
        logger.warning("correlation_id.missing", extra={"message_id": record["messageId"]})
    parsed, error_code = contract.validate(record["body"], VALIDATE)
    if parsed is None:
        logger.warning("event.rejected",
                       extra={"error_code": error_code, "message_id": record["messageId"]})
        return
    try:
        contract.check_version(parsed, CFG.accepted_versions)
    except contract.UnsupportedSchemaVersion as exc:
        logger.error("event.unsupported_version",
                     extra={"error_type": type(exc).__name__, "error_code": str(exc),
                            "event_id": parsed["event_id"], "message_id": record["messageId"],
                            "pnr": parsed["pnr"], "ticket_number": parsed["ticket_number"]})
        raise
    logger.info("event.accepted",
                extra={"event_id": parsed["event_id"], "event_type": parsed["event_type"],
                       "pnr": parsed["pnr"], "ticket_number": parsed["ticket_number"],
                       "message_id": record["messageId"],
                       "boundary": "sqs(refund_events)->lambda(refund_consumer)"})


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    _CIDS.clear()
    _CIDS.update({r["messageId"]: _correlation_id(r) for r in records})
    if records:
        logger.set_correlation_id(_CIDS[records[0]["messageId"]][0])
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream,
                                  [archive.archive_line(r, _CIDS[r["messageId"]][0]) for r in records])
        logger.info("batch.archived", extra={"record_count": n})
    except Exception as exc:
        logger.error("batch.archive_failed",
                     extra={"error_type": type(exc).__name__, "record_count": len(records)})
        raise
    return process_partial_response(event=event, record_handler=_process_record,
                                    processor=PROCESSOR, context=context)
