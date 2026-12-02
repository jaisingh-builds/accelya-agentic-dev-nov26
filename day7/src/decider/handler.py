"""Lambda refund-decider: hop 5 of docs/REFERENCE_ARCHITECTURE.md, steps 5a-5h.

Batch: 5a archive every raw record first, then SqsFifoPartialProcessor(skip_group_on_error=True): a failing record
returns itself and the rest of its PNR group; other PNRs carry on.
Record: correlation_id (attribute only) -> 5c validate -> 5b idempotency -> 5d booking + ticket -> 5e decide
-> 5f commit (CommitConflict: back to 5b, at most 3 tries) -> 5g emit -> 5h mark emitted.
Any exception: event.retrying / event.dead_lettering (ERROR, error_type, error_code), then re-raise.
Those lines are the dead-letter trail. Never logged: fare_amount, refund_amount, passenger_name, contact_email.
"""
import hashlib
import json
import re
import time

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

import archive
import config
import contract
import decide
import emit
import log
import ref_data
import store as store_mod

CFG = config.load_config()
logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = store_mod.Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = emit.Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"
CID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
COMMIT_TRIES = 3
RECORD_KEYS = ["message_id", "attempt", "event_id", "event_type", "pnr", "ticket_number"]
ERROR_CODES = {"BookingNotFound": "booking_not_found", "UnsupportedSchemaVersion": "version",
               "CommitConflict": "commit_conflict"}


def correlation_id_of(record):
    """(correlation_id, minted?) from messageAttributes.correlation_id only, never the body."""
    cid = ((record.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue")
    if isinstance(cid, str) and CID_RE.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def decision_record(event, cid, decision, rule_id, amount, decision_id=None):
    """The decision record (reference doc 5g). No passenger_name, no contact_email."""
    return {"decision_id": decision_id or event.get("event_id"), "event_id": event.get("event_id"),
            "correlation_id": cid, "pnr": event.get("pnr"), "ticket_number": event.get("ticket_number"),
            "currency": event.get("currency"), "cancellation_timestamp": event.get("cancellation_timestamp"),
            "schema_version": event.get("schema_version"), "decision": decision, "refund_rule_id": rule_id,
            "refund_amount": amount,
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                     "code_version": CFG.code_version}}


def payload_sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def quarantine_invalid(raw, cid, started):
    """5c, schema: bad data is decided (R-INVALID), never retried."""
    try:
        event = json.loads(raw["body"])
    except ValueError:
        event = {}
    eid = event.get("event_id")
    key_id = eid if isinstance(eid, str) and EVENT_ID_RE.match(eid) else raw["messageId"]
    if key_id == eid:
        logger.append_keys(event_id=eid)                    # a well-formed id is safe to log; the rest of the body is not
    emitter.quarantine("schema", key_id, raw["body"])
    rec = decision_record({"event_id": key_id}, cid, "REJECT", "R-INVALID", "0.00", decision_id=key_id)
    emitter.emit(rec)
    logger.info("refund.decided", extra={"decision": "REJECT", "refund_rule_id": "R-INVALID", "error_code": "schema",
                                         "duration_ms": round((time.monotonic() - started) * 1000, 1)})


def decide_event(event, cid, started):
    """5b-5h for a valid event. Returns after logging exactly one outcome line."""
    sha = payload_sha(event)
    event_id = event["event_id"]
    for attempt in range(COMMIT_TRIES):
        # 5b idempotency
        seen = store.get_idempotency(event_id)
        if seen is not None:
            if seen["payload_sha256"] != sha:
                emitter.emit(decision_record(event, cid, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                             decision_id=f"{event_id}-conflict-{sha[:8]}"))
                logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
            elif seen["emitted"]:
                logger.info("refund.duplicate_skipped")
            else:
                emitter.emit(seen["record"])                   # the STORED decision, never recomputed
                store.mark_emitted(event_id)
                logger.info("refund.reemitted", extra={"decision": seen["record"]["decision"],
                                                       "refund_rule_id": seen["record"]["refund_rule_id"]})
            return

        # 5d booking + ticket, 5e decide
        booking = REF.booking(event["ticket_number"])
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)
        rec = decision_record(event, cid, d.decision, d.refund_rule_id, d.refund_amount)

        # 5f commit
        try:
            store.commit(event_id, sha, rec, event["ticket_number"], ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except store_mod.CommitConflict:
            if attempt == COMMIT_TRIES - 1:
                raise
            continue

        # 5g emit, 5h mark
        emitter.emit(rec)
        store.mark_emitted(event_id)
        logger.info("refund.decided", extra={"decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                             "duration_ms": round((time.monotonic() - started) * 1000, 1)})
        return


def record_handler(record, cid, minted):
    raw = record.raw_event
    started = time.monotonic()
    attempt = int(raw.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(RECORD_KEYS)
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY, message_id=raw["messageId"], attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")
    try:
        # 5c validate
        event, error_code = contract.validate(raw["body"], VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return
        if error_code == "schema":
            quarantine_invalid(raw, cid, started)
            return
        logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                           ticket_number=event["ticket_number"])
        contract.check_version(event, CFG.accepted_versions)
        decide_event(event, cid, started)
    except Exception as e:
        name = type(e).__name__
        logger.error("event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying",
                     extra={"error_type": name, "error_code": ERROR_CODES.get(name, "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {r["messageId"]: correlation_id_of(r) for r in records}
    if records:
        logger.append_keys(correlation_id=cids[records[0]["messageId"]][0], boundary=ARCHIVE_BOUNDARY)

    # 5a archive every raw record first
    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except archive.ArchiveError:
        logger.error("batch.archive_failed", extra={"error_type": "ArchiveError", "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"record_count": len(records)})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(
        event=event, processor=processor, context=context,
        record_handler=lambda record: record_handler(record, *cids[record.raw_event["messageId"]]))   # Powertools passes record=
