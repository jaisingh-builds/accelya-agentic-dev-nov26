"""Lambda entry point for the refund-events FIFO queue (Module 6).

Per batch:  archive EVERY raw record (archive.archive_batch) before any other logic; on failure log
            batch.archive_failed (ERROR) and re-raise, so the whole batch is retried (nothing was processed yet).
Per record: correlation_id from messageAttributes.correlation_id (never the body), else mint m6-<12 hex> and warn;
            malformed event  -> event.rejected (WARNING, error_code), no raise: a DATA problem, retrying won't fix it;
            unsupported version -> event.unsupported_version (ERROR) and RAISE: a DEPLOYMENT problem, retry / DLQ;
            otherwise event.accepted with its identifiers.
Partial batch: SqsFifoPartialProcessor(skip_group_on_error=True): a failed record fails the rest of ITS PNR only.
Logs carry only keys from docs/logging-contract.json: never a fare, a name, an email or the body.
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
_CID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")      # docs/logging-contract.json value_rules.correlation_id


def _attribute_cid(raw):
    """The correlation id from the SQS message attribute, or None when it is missing or not contract-shaped."""
    attr = (raw.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue") or attr.get("string_value")
    return cid if isinstance(cid, str) and _CID.match(cid) else None


def _resolve_cids(records):
    """message_id -> (correlation_id, minted?). Decided once, so the archive and the logs agree."""
    out = {}
    for raw in records:
        cid = _attribute_cid(raw)
        out[raw["messageId"]] = (cid, False) if cid else (f"m6-{uuid.uuid4().hex[:12]}", True)
    return out


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = _resolve_cids(records)
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]][0])

    # 5a: archive the raw batch first, valid or not
    try:
        lines = [archive.archive_line(raw, cids[raw["messageId"]][0]) for raw in records]
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as e:
        logger.error("batch.archive_failed", extra={"error_type": type(e).__name__, "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"record_count": len(records)})

    def record_handler(record):
        message_id = record.message_id
        cid, minted = cids.get(message_id) or (f"m6-{uuid.uuid4().hex[:12]}", True)
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("correlation_id.missing", extra={"message_id": message_id})

        ev, error_code = contract.validate(record.body, VALIDATE)
        if ev is None:
            logger.warning("event.rejected", extra={"message_id": message_id, "error_code": error_code})
            return None

        try:
            contract.check_version(ev, CFG.accepted_versions)
        except contract.UnsupportedSchemaVersion as e:
            logger.error("event.unsupported_version", extra={
                "message_id": message_id, "event_id": ev["event_id"], "pnr": ev["pnr"],
                "error_type": type(e).__name__, "error_code": ev["schema_version"]})
            raise

        logger.info("event.accepted", extra={
            "boundary": BOUNDARY, "event_id": ev["event_id"], "event_type": ev["event_type"],
            "pnr": ev["pnr"], "ticket_number": ev["ticket_number"], "message_id": message_id})
        return ev["event_id"]

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
