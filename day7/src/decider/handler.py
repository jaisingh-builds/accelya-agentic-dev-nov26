"""Lambda refund-decider: hop 5 of docs/REFERENCE_ARCHITECTURE.md, steps 5a-5h.
Lab 3: write this with your assistant (day7/prompts/m7-prompts.md, Part B). This docstring is the specification.

Module level (built once per cold start; tests replace firehose, store and emitter with fakes):
  CFG = config.load_config();  logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)
  firehose = boto3.client("firehose");  store = store.Store(<dynamodb client>, CFG.idempotency_table, CFG.ticket_table)
  emitter = emit.Emitter(firehose, <sns client>, <s3 client>, CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
  VALIDATE = contract.load_validator(CFG.schema_path);  REF = ref_data.load_ref(CFG.ref_dir)
  BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"

handler(event, context)  (decorate with @logger.inject_lambda_context(clear_state=True)):
  5a archive.archive_batch() every raw record FIRST (as Day 6). Batch lines use the first record's correlation_id and
     boundary "lambda(refund_decider)->firehose(refund_archive)": batch.archived INFO with record_count;
     ArchiveError -> batch.archive_failed ERROR with error_type, then raise (nothing decided: the batch comes back).
  then SqsFifoPartialProcessor(skip_group_on_error=True) with processor.raise_on_entire_batch_failure = False,
  and return process_partial_response(...).

record_handler(record):
  correlation_id from messageAttributes.correlation_id (pattern ^[A-Za-z0-9._:-]{1,64}$); if missing or bad,
  mint "m7-" + sha256(messageId)[:12] and log correlation_id.missing WARNING. append_keys(correlation_id, boundary).
  attempt = int(attributes.ApproximateReceiveCount). Every line for the record carries message_id and attempt.
  5c contract.validate():
     not_json / not_object -> event.rejected WARNING with error_code; stop (no event_id to decide on).
     schema -> emitter.quarantine("schema", <event_id if it matches ^[A-Za-z0-9-]{1,40}$ else messageId>, body),
               emit a record {decision REJECT, refund_rule_id R-INVALID, refund_amount "0.00", ...}, log refund.decided.
     valid -> from here every line also carries event_id, event_type, pnr, ticket_number.
     contract.check_version() raises UnsupportedSchemaVersion for a version CFG doesn't accept: let it raise.
  5b store.get_idempotency(event_id); sha = sha256 of json.dumps(event, sort_keys=True, separators=(",", ":")):
     found, different sha   -> emit MANUAL_REVIEW R-CONFLICT (decision_id = f"{event_id}-conflict-{sha[:8]}"),
                               log refund.conflict WARNING; stop. The stored decision is untouched.
     found, same sha, emitted     -> log refund.duplicate_skipped INFO; stop.
     found, same sha, not emitted -> emit the STORED record (never recompute), store.mark_emitted, log refund.reemitted.
  5d booking = REF.booking(ticket_number)  (raises BookingNotFound: let it raise);  ticket = store.get_ticket(...)
  5e d = decide.decide(event, ticket, booking, REF)
  5f store.commit(event_id, sha, record, ticket_number, ticket["version"], d.new_state, cancellation_timestamp,
                  advance = d.refund_rule_id != "R-STALE");  CommitConflict -> back to 5b, at most 3 times, then raise.
  5g emitter.emit(record)   5h store.mark_emitted(event_id)   then log refund.decided INFO with decision,
     refund_rule_id and duration_ms.
  The decision record: decision_id (= event_id), event_id, correlation_id, pnr, ticket_number, currency,
     cancellation_timestamp, schema_version, decision, refund_rule_id, refund_amount,
     pins = {rules_sha256, ref_data_sha256 (from REF), code_version (from CFG)}.  Never passenger_name or contact_email.
  ANY exception: log ERROR "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying", with
     error_type (the class name) and error_code (booking_not_found | version | commit_conflict | unexpected); re-raise.
     These lines ARE the dead-letter trail (Lab 4): from logs alone, every attempt of a message that reached the DLQ.
Never log fare_amount, refund_amount, passenger_name or contact_email (logging contract v1.2).
"""
import hashlib
import json
import re
import time

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

import config
import contract
import decide
import emit
import log
import ref_data
import store as store_mod
from archive import ArchiveError, archive_batch, archive_line
from emit import Emitter
from store import CommitConflict, Store

CFG = config.load_config()
logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = Emitter(firehose, boto3.client("sns"), boto3.client("s3"),
                  CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"
CID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EID_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
COMMIT_ATTEMPTS = 3


def _correlation_id(record):
    cid = (record.get("messageAttributes") or {}).get("correlation_id", {}).get("stringValue")
    if cid and CID_RE.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def _decision_record(event, cid, decision, rule_id, amount, decision_id=None):
    return {"decision_id": decision_id or event["event_id"], "event_id": event["event_id"],
            "correlation_id": cid, "pnr": event.get("pnr"), "ticket_number": event.get("ticket_number"),
            "currency": event.get("currency"), "cancellation_timestamp": event.get("cancellation_timestamp"),
            "schema_version": event.get("schema_version"), "decision": decision, "refund_rule_id": rule_id,
            "refund_amount": amount,
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                     "code_version": CFG.code_version}}


def _decide_and_commit(event, ticket_number, sha, cid):
    """5b/5d/5e/5f as one retryable unit: re-read on CommitConflict, at most 3 commits."""
    for _ in range(COMMIT_ATTEMPTS):
        seen = store.get_idempotency(event["event_id"])
        if seen:
            return "seen", seen
        ticket = store.get_ticket(ticket_number)
        booking = REF.booking(ticket_number)
        d = decide.decide(event, ticket, booking, REF)
        record = _decision_record(event, cid, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(event["event_id"], sha, record, ticket_number, ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=(d.refund_rule_id != "R-STALE"))
            return "decided", (d, record)
        except CommitConflict:
            continue
    raise CommitConflict(event["event_id"])


def process(record):
    mid = record["messageId"]
    attempt = int(record["attributes"].get("ApproximateReceiveCount", "1"))
    cid, minted = _correlation_id(record)
    logger.set_correlation_id(cid)
    base = {"boundary": BOUNDARY, "message_id": mid, "attempt": attempt}
    started = time.time()
    if minted:
        logger.warning("correlation_id.missing", extra=base)

    event, code = contract.validate(record["body"], VALIDATE)          # 5c
    if event is None:
        if code == "schema":
            payload = json.loads(record["body"])
            eid = payload.get("event_id")
            key_id = eid if eid and EID_RE.match(eid) else mid
            emitter.quarantine("schema", key_id, record["body"])
            payload.setdefault("event_id", key_id)
            rec = _decision_record(payload, cid, "REJECT", "R-INVALID", "0.00")
            emitter.emit(rec)
            logger.info("refund.decided", extra={**base, "event_id": rec["event_id"],
                                                 "decision": "REJECT", "refund_rule_id": "R-INVALID",
                                                 "duration_ms": int((time.time() - started) * 1000)})
        else:
            logger.warning("event.rejected", extra={**base, "error_code": code})
        return
    contract.check_version(event, CFG.accepted_versions)               # raises UnsupportedSchemaVersion

    extra = {**base, "event_id": event["event_id"], "event_type": event["event_type"],
             "pnr": event["pnr"], "ticket_number": event["ticket_number"]}
    sha = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    outcome, payload = _decide_and_commit(event, event["ticket_number"], sha, cid)   # 5b/5d/5e/5f
    if outcome == "seen":
        seen = payload
        if seen["payload_sha256"] != sha:
            rec = _decision_record(event, cid, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                   decision_id=f"{event['event_id']}-conflict-{sha[:8]}")
            emitter.emit(rec)
            logger.warning("refund.conflict", extra=extra)
        elif seen["emitted"]:
            logger.info("refund.duplicate_skipped", extra=extra)
        else:
            emitter.emit(seen["record"])
            store.mark_emitted(event["event_id"])
            logger.info("refund.reemitted", extra=extra)
        return

    d, rec = payload
    emitter.emit(rec)                                                  # 5g
    store.mark_emitted(event["event_id"])                              # 5h
    logger.info("refund.decided", extra={**extra, "decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                         "duration_ms": int((time.time() - started) * 1000)})


def _error_code(e):
    if isinstance(e, ref_data.BookingNotFound):
        return "booking_not_found"
    if isinstance(e, contract.UnsupportedSchemaVersion):
        return "version"
    if isinstance(e, CommitConflict):
        return "commit_conflict"
    return "unexpected"


def record_handler(record):
    attempt = int(record["attributes"].get("ApproximateReceiveCount", "1"))
    try:
        process(record)
    except Exception as e:
        mid = record["messageId"]
        message = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        extra = {"boundary": BOUNDARY, "message_id": mid, "attempt": attempt,
                 "error_type": type(e).__name__, "error_code": _error_code(e)}
        try:
            ev = json.loads(record["body"])
            if isinstance(ev, dict):
                extra.update({"event_id": ev.get("event_id"), "event_type": ev.get("event_type"),
                              "pnr": ev.get("pnr"), "ticket_number": ev.get("ticket_number")})
        except ValueError:
            pass
        logger.error(message, extra=extra)
        raise


processor = SqsFifoPartialProcessor(skip_group_on_error=True)
processor.raise_on_entire_batch_failure = False


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]
    cids = {r["messageId"]: _correlation_id(r)[0] for r in records}
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]])
    try:
        archive_batch(firehose, CFG.archive_stream,
                      [archive_line(r, cids[r["messageId"]]) for r in records])          # 5a
        logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(records)})
    except Exception as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY,
                                                    "error_type": type(e).__name__})
        raise
    return process_partial_response(event=event, record_handler=record_handler,
                                    processor=processor, context=context)
