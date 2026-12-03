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

_CID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9-]{1,40}$")
_RECORD_KEYS = ["message_id", "attempt", "event_id", "event_type", "pnr", "ticket_number"]
_ERROR_CODES = {
    ref_data.BookingNotFound: "booking_not_found",
    contract.UnsupportedSchemaVersion: "version",
    store_mod.CommitConflict: "commit_conflict",
}
MAX_COMMIT_TRIES = 3


class _Done(Exception):
    """Internal: the record is finished (skip, re-emit or conflict) before a new decision."""


def _correlation_id(raw):
    cid = raw.get("messageAttributes", {}).get("correlation_id", {}).get("stringValue")
    if cid and _CID.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(raw["messageId"].encode()).hexdigest()[:12], True


def _sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _record(event, decision_id, correlation_id, decision, refund_rule_id, refund_amount):
    """The decision record. Only identifiers and the decision: never passenger_name or contact_email."""
    return {
        "decision_id": decision_id,
        "event_id": event.get("event_id"),
        "correlation_id": correlation_id,
        "pnr": event.get("pnr"),
        "ticket_number": event.get("ticket_number"),
        "currency": event.get("currency"),
        "cancellation_timestamp": event.get("cancellation_timestamp"),
        "schema_version": event.get("schema_version"),
        "decision": decision,
        "refund_rule_id": refund_rule_id,
        "refund_amount": refund_amount,
        "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                 "code_version": CFG.code_version},
    }


# ---- 5c: bad data ----
def _quarantine_schema(body, raw, correlation_id, started):
    try:
        loose = json.loads(body)
    except ValueError:
        loose = {}
    eid = loose.get("event_id")
    key_id = eid if isinstance(eid, str) and _EVENT_ID.match(eid) else raw["messageId"]
    emitter.quarantine("schema", key_id, body)
    # only identifiers that survived validation could be logged; this event failed it, so use the safe key id only
    rec = _record({"event_id": key_id, "pnr": str(loose.get("pnr") or "")}, key_id, correlation_id,
                  "REJECT", "R-INVALID", "0.00")
    emitter.emit(rec)
    extra = {"decision": "REJECT", "refund_rule_id": "R-INVALID", "error_code": "schema",
             "duration_ms": _ms(started)}
    if key_id == eid:
        extra["event_id"] = key_id
    logger.info("refund.decided", extra=extra)


# ---- 5b: idempotency ----
def _check_idempotency(event, sha, correlation_id):
    seen = store.get_idempotency(event["event_id"])
    if seen is None:
        return
    if seen["payload_sha256"] != sha:
        rec = _record(event, f"{event['event_id']}-conflict-{sha[:8]}", correlation_id,
                      "MANUAL_REVIEW", "R-CONFLICT", "0.00")
        emitter.emit(rec)
        logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
        raise _Done
    if seen["emitted"]:
        logger.info("refund.duplicate_skipped")
        raise _Done
    stored = seen["record"]
    emitter.emit(stored)                               # never recompute: the stored decision IS the decision
    store.mark_emitted(event["event_id"])
    logger.info("refund.reemitted", extra={"decision": stored.get("decision"),
                                           "refund_rule_id": stored.get("refund_rule_id")})
    raise _Done


def _ms(started):
    return round((time.perf_counter() - started) * 1000, 1)


def _decide_and_commit(event, correlation_id):
    sha = _sha(event)
    for _ in range(MAX_COMMIT_TRIES):
        _check_idempotency(event, sha, correlation_id)                               # 5b
        booking = REF.booking(event["ticket_number"])                                # 5d
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)                               # 5e
        rec = _record(event, event["event_id"], correlation_id, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(event["event_id"], sha, rec, event["ticket_number"], ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")  # 5f
            return rec
        except store_mod.CommitConflict:
            continue                                                                 # back to 5b
    raise store_mod.CommitConflict(event["event_id"])


def record_handler(record):
    raw = getattr(record, "raw_event", record)
    started = time.perf_counter()
    correlation_id, minted = _correlation_id(raw)
    attempt = int(raw.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(_RECORD_KEYS)
    logger.append_keys(correlation_id=correlation_id, boundary=BOUNDARY, message_id=raw["messageId"], attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")
    try:
        body = raw["body"]
        event, err = contract.validate(body, VALIDATE)                               # 5c
        if err in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": err})
            return
        if err == "schema":
            _quarantine_schema(body, raw, correlation_id, started)
            return
        logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                           ticket_number=event["ticket_number"])
        contract.check_version(event, CFG.accepted_versions)
        try:
            rec = _decide_and_commit(event, correlation_id)
        except _Done:
            return
        emitter.emit(rec)                                                            # 5g
        store.mark_emitted(event["event_id"])                                        # 5h
        logger.info("refund.decided", extra={"decision": rec["decision"], "refund_rule_id": rec["refund_rule_id"],
                                             "duration_ms": _ms(started)})
    except Exception as e:
        name = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(name, extra={"error_type": type(e).__name__, "error_code": _ERROR_CODES.get(type(e), "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    first_cid = _correlation_id(records[0])[0] if records else "m7-empty-batch"
    logger.append_keys(correlation_id=first_cid)
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream,
                                  [archive.archive_line(r, _correlation_id(r)[0]) for r in records])   # 5a
    except archive.ArchiveError as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": n})
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
