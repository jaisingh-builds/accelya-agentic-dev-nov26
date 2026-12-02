"""Lambda entry point for the refund-events FIFO queue (Module 6).

Per batch: archive EVERY raw record to Firehose first (a replay can rebuild any decision);
if archiving fails, raise - nothing was processed yet, so the batch retry is safe.
Per record: correlation_id from message attributes (never the body); malformed events are
data problems (log + skip, no retry); unsupported schema versions are deployment problems
(log + raise, so the record can reach the DLQ).
"""
import re
import uuid

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

from archive import archive_batch, archive_line
from config import load_config
from contract import check_version, load_validator, validate
from log import build_logger

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id)
firehose = boto3.client("firehose")
VALIDATE = load_validator(CFG.schema_path)

CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
IN_BOUNDARY = "sqs(refund_events)->lambda(refund_consumer)"
OUT_BOUNDARY = "lambda(refund_consumer)->firehose(archive)"

processor = SqsFifoPartialProcessor(skip_group_on_error=True)
processor.raise_on_entire_batch_failure = False     # return the failures even if every record failed


def _correlation_id(record):
    val = ((record.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue", "")
    return val if CID_OK.match(val or "") else None


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])

    cids = {}
    for rec in records:
        cid = _correlation_id(rec)
        if cid is None:
            cid = f"m6-{uuid.uuid4().hex[:12]}"
            logger.set_correlation_id(cid)
            logger.warning("correlation_id.missing", extra={"boundary": IN_BOUNDARY,
                                                            "message_id": rec["messageId"]})
        cids[rec["messageId"]] = cid

    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]])
    try:
        archive_batch(firehose, CFG.archive_stream,
                      [archive_line(r, cids[r["messageId"]]) for r in records])
        logger.info("batch.archived", extra={"boundary": OUT_BOUNDARY, "record_count": len(records)})
    except Exception as e:
        logger.error("batch.archive_failed", extra={"boundary": OUT_BOUNDARY,
                                                    "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise

    def process(record):
        logger.set_correlation_id(cids[record["messageId"]])
        ev, code = validate(record["body"], VALIDATE)
        if ev is None:
            logger.warning("event.rejected", extra={"boundary": IN_BOUNDARY,
                                                    "message_id": record["messageId"], "error_code": code})
            return
        try:
            check_version(ev, CFG.accepted_versions)
        except Exception as e:
            logger.error("event.unsupported_version", extra={"boundary": IN_BOUNDARY,
                                                             "message_id": record["messageId"],
                                                             "error_type": type(e).__name__,
                                                             "error_code": str(e)})
            raise
        logger.info("event.accepted", extra={"boundary": IN_BOUNDARY,
                                             "event_id": ev["event_id"], "event_type": ev["event_type"],
                                             "pnr": ev["pnr"], "ticket_number": ev["ticket_number"],
                                             "message_id": record["messageId"]})

    return process_partial_response(event=event, record_handler=process, processor=processor, context=context)
