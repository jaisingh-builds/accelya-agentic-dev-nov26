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
import functools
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
from ref_data import BookingNotFound
from store import CommitConflict, Store

CFG = config.load_config()
logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = emit.Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)
BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"

CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID = re.compile(r"^[A-Za-z0-9-]{1,40}$")
EVENT_KEYS = ["event_id", "event_type", "pnr", "ticket_number"]
COMMIT_ATTEMPTS = 3
ERROR_CODES = {BookingNotFound: "booking_not_found", contract.UnsupportedSchemaVersion: "version",
               CommitConflict: "commit_conflict"}


# ---------- helpers ----------
def correlation_id_of(record):
    """(correlation_id, minted). Only the message attribute counts; a minted id is derived from the messageId,
    so every redelivery of the same message carries the same id."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CORRELATION_ID.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def payload_sha256(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pins():
    return {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256, "code_version": CFG.code_version}


def decision_record(decision_id, src, correlation_id, decision, refund_rule_id, refund_amount):
    """src: the event (or what could be read of an invalid one). Only the listed fields: never a name or an email."""
    def text(k):
        v = src.get(k)
        return v if isinstance(v, str) else None
    return {"decision_id": decision_id, "event_id": text("event_id") or decision_id, "correlation_id": correlation_id,
            "pnr": text("pnr"), "ticket_number": text("ticket_number"), "currency": text("currency"),
            "cancellation_timestamp": text("cancellation_timestamp"), "schema_version": text("schema_version"),
            "decision": decision, "refund_rule_id": refund_rule_id, "refund_amount": refund_amount, "pins": pins()}


def elapsed_ms(started):
    return round((time.perf_counter() - started) * 1000, 1)


# ---------- 5c: an event that fails the schema is decided, not retried ----------
def reject_invalid(record, correlation_id, started):
    try:
        parsed = json.loads(record.body)
    except ValueError:
        parsed = {}
    raw_id = parsed.get("event_id") if isinstance(parsed, dict) else None
    key_id = raw_id if isinstance(raw_id, str) and EVENT_ID.match(raw_id) else record.message_id
    emitter.quarantine("schema", key_id, record.body)
    rec = decision_record(key_id, {"event_id": key_id} if not isinstance(parsed, dict) else {**parsed, "event_id": key_id},
                          correlation_id, "REJECT", "R-INVALID", "0.00")
    emitter.emit(rec)
    logger.info("refund.decided", extra={"event_id": key_id, "decision": "REJECT", "refund_rule_id": "R-INVALID",
                                         "error_code": "schema", "duration_ms": elapsed_ms(started)})


# ---------- 5b: an event_id we have seen before ----------
def handle_seen(event, sha, seen, correlation_id):
    event_id = event["event_id"]
    if seen["payload_sha256"] != sha:
        rec = decision_record(f"{event_id}-conflict-{sha[:8]}", event, correlation_id, "MANUAL_REVIEW", "R-CONFLICT",
                              "0.00")
        emitter.emit(rec)
        logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
        return
    if seen["emitted"]:
        logger.info("refund.duplicate_skipped")
        return
    stored = seen["record"]                                  # never recompute: emit exactly what was committed
    emitter.emit(stored)
    store.mark_emitted(event_id)
    logger.info("refund.reemitted", extra={"decision": stored["decision"], "refund_rule_id": stored["refund_rule_id"]})


# ---------- one record ----------
def decide_record(record, cid, minted, started):
    if minted:
        logger.warning("correlation_id.missing")

    event, error_code = contract.validate(record.body, VALIDATE)
    if error_code in ("not_json", "not_object"):
        logger.warning("event.rejected", extra={"error_code": error_code})
        return
    if error_code == "schema":
        reject_invalid(record, cid, started)
        return

    logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                       ticket_number=event["ticket_number"])
    contract.check_version(event, CFG.accepted_versions)

    sha = payload_sha256(event)
    for _ in range(COMMIT_ATTEMPTS):
        seen = store.get_idempotency(event["event_id"])                               # 5b
        if seen is not None:
            handle_seen(event, sha, seen, cid)
            return
        booking = REF.booking(event["ticket_number"])                                 # 5d
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)                                # 5e
        rec = decision_record(event["event_id"], event, cid, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(event["event_id"], sha, rec, event["ticket_number"], ticket["version"], d.new_state,  # 5f
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
            break
        except CommitConflict:
            continue                                                                  # someone got there first: re-read
    else:
        raise CommitConflict(event["event_id"])

    emitter.emit(rec)                                                                 # 5g
    store.mark_emitted(event["event_id"])                                             # 5h
    logger.info("refund.decided", extra={"decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                         "duration_ms": elapsed_ms(started)})


def record_handler(record, cids):
    started = time.perf_counter()
    cid, minted = cids[record.message_id]
    attempt = int(record.attributes.approximate_receive_count)
    logger.remove_keys(EVENT_KEYS)                         # nothing carries over from the previous record
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY, message_id=record.message_id, attempt=attempt)
    try:
        decide_record(record, cid, minted, started)
    except Exception as e:                                 # every failure leaves one trail line, then is retried
        name = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(name, extra={"error_type": type(e).__name__, "error_code": ERROR_CODES.get(type(e), "unexpected")})
        raise


# ---------- the batch ----------
@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records") or []
    if not records:
        return {"batchItemFailures": []}

    cids = {r["messageId"]: correlation_id_of(r) for r in records}
    logger.append_keys(correlation_id=cids[records[0]["messageId"]][0])               # batch lines: first record's id
    lines = [archive.archive_line(r, cids[r["messageId"]][0]) for r in records]      # 5a, before any logic
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except archive.ArchiveError as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(lines)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": n})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    # Powertools calls the record handler as handler(record=...), so the bound argument must be named record.
    return process_partial_response(event=event, record_handler=functools.partial(record_handler, cids=cids),
                                    processor=processor, context=context)
