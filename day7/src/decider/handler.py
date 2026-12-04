"""Lambda refund-decider: hop 5 of docs/REFERENCE_ARCHITECTURE.md, steps 5a-5h.
Lab 3: written from the specification below (day7/prompts/m7-prompts.md, Part B).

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
MAX_COMMIT_TRIES = 3
_CID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9-]{1,40}$")
_RECORD_KEYS = ["message_id", "attempt", "event_id", "event_type", "pnr", "ticket_number"]
_ERROR_CODES = {ref_data.BookingNotFound: "booking_not_found", contract.UnsupportedSchemaVersion: "version",
                store_mod.CommitConflict: "commit_conflict"}


# ---------- helpers ----------
def _correlation_id(raw):
    """(correlation_id, minted?) from the message attribute only, never the body."""
    value = ((raw.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue")
    if isinstance(value, str) and _CID.match(value):
        return value, False
    return "m7-" + hashlib.sha256(raw["messageId"].encode()).hexdigest()[:12], True


def _payload_sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _record(src, correlation_id, decision, refund_rule_id, refund_amount, decision_id=None):
    """The decision record. Built field by field from the event: passenger_name / contact_email never get in."""
    return {"decision_id": decision_id or src.get("event_id"), "event_id": src.get("event_id"),
            "correlation_id": correlation_id, "pnr": src.get("pnr"), "ticket_number": src.get("ticket_number"),
            "currency": src.get("currency"), "cancellation_timestamp": src.get("cancellation_timestamp"),
            "schema_version": src.get("schema_version"), "decision": decision, "refund_rule_id": refund_rule_id,
            "refund_amount": refund_amount,
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                     "code_version": CFG.code_version}}


def _ms(started):
    return int((time.perf_counter() - started) * 1000)


# ---------- 5a ----------
def _archive(raws, cids):
    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in raws]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)
    except archive.ArchiveError as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(raws)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(raws)})


# ---------- 5c: schema-invalid -> quarantine + R-INVALID ----------
def _reject_invalid(raw_body, message_id, correlation_id, started):
    try:
        src = json.loads(raw_body)
    except ValueError:
        src = {}
    src = src if isinstance(src, dict) else {}
    eid = src.get("event_id")
    key_id = eid if isinstance(eid, str) and _EVENT_ID.match(eid) else message_id
    emitter.quarantine("schema", key_id, raw_body)
    record = _record(src, correlation_id, "REJECT", "R-INVALID", "0.00", decision_id=key_id)
    record["event_id"] = key_id
    emitter.emit(record)
    # event_id = the quarantine key (pattern-checked above), so the R-INVALID decision is findable by event_id
    logger.info("refund.decided", extra={"event_id": key_id, "decision": "REJECT", "refund_rule_id": "R-INVALID",
                                         "error_code": "schema", "duration_ms": _ms(started)})


# ---------- 5b-5h for a valid event ----------
def _decide_and_commit(event, correlation_id, started):
    event_id, ticket_number = event["event_id"], event["ticket_number"]
    sha = _payload_sha(event)
    for _ in range(MAX_COMMIT_TRIES):
        # 5b idempotency
        stored = store.get_idempotency(event_id)
        if stored is not None:
            if stored["payload_sha256"] != sha:
                emitter.emit(_record(event, correlation_id, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                     decision_id=f"{event_id}-conflict-{sha[:8]}"))
                logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
                return
            if stored["emitted"]:
                logger.info("refund.duplicate_skipped")
                return
            rec = stored["record"]                       # never recompute: the stored decision is the decision
            emitter.emit(rec)
            store.mark_emitted(event_id)
            logger.info("refund.reemitted", extra={"decision": rec.get("decision"),
                                                   "refund_rule_id": rec.get("refund_rule_id")})
            return
        # 5d booking + ticket
        booking = REF.booking(ticket_number)
        ticket = store.get_ticket(ticket_number)
        # 5e
        d = decide.decide(event, ticket, booking, REF)
        record = _record(event, correlation_id, d.decision, d.refund_rule_id, d.refund_amount)
        # 5f
        try:
            store.commit(event_id, sha, record, ticket_number, ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except store_mod.CommitConflict:
            continue                                     # someone got there first: back to 5b
        # 5g, 5h
        emitter.emit(record)
        store.mark_emitted(event_id)
        logger.info("refund.decided", extra={"decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                             "duration_ms": _ms(started)})
        return
    raise store_mod.CommitConflict(event_id)


# ---------- one SQS record ----------
def _process(record, cids):
    started = time.perf_counter()
    raw = record.raw_event
    mid = raw["messageId"]
    attempt = int(raw.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    correlation_id, minted = cids[mid]
    logger.remove_keys(_RECORD_KEYS)                     # nothing from the previous record leaks into this one
    logger.append_keys(correlation_id=correlation_id, boundary=BOUNDARY, message_id=mid, attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")
    try:
        event, error_code = contract.validate(raw["body"], VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return None
        if error_code == "schema":
            _reject_invalid(raw["body"], mid, correlation_id, started)
            return None
        logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                           ticket_number=event["ticket_number"])
        contract.check_version(event, CFG.accepted_versions)
        _decide_and_commit(event, correlation_id, started)
        return event["event_id"]
    except Exception as e:                               # the dead-letter trail: one ERROR line per failed attempt
        name = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(name, extra={"error_type": type(e).__name__, "error_code": _ERROR_CODES.get(type(e), "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    raws = event.get("Records", [])
    cids = {r["messageId"]: _correlation_id(r) for r in raws}
    if raws:
        logger.set_correlation_id(cids[raws[0]["messageId"]][0])   # batch lines: the first record's id
    _archive(raws, cids)                                             # 5a: before ANY decision

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=lambda record: _process(record, cids),
                                    processor=processor, context=context)
