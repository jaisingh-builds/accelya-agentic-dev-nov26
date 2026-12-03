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
emitter = emit.Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn,
                       CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"
CORRELATION_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
EVENT_KEYS = ("event_id", "event_type", "pnr", "ticket_number")
MAX_COMMIT_ATTEMPTS = 3
ERROR_CODES = {
    ref_data.BookingNotFound: "booking_not_found",
    contract.UnsupportedSchemaVersion: "version",
    store_mod.CommitConflict: "commit_conflict",
}


# ---------------------------------------------------------------- helpers
def _correlation_id(record):
    """(correlation_id, minted?) from the message attribute, never from the body."""
    attr = (record.get("messageAttributes") or {}).get("correlation_id") or {}
    cid = attr.get("stringValue")
    if isinstance(cid, str) and CORRELATION_RE.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def _sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _pins():
    return {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256, "code_version": CFG.code_version}


def _record(event, correlation_id, decision, refund_rule_id, refund_amount, decision_id=None):
    """The decision record. Built field by field from the event: passenger_name and contact_email never get in."""
    return {"decision_id": decision_id or event["event_id"], "event_id": event["event_id"],
            "correlation_id": correlation_id, "pnr": event["pnr"], "ticket_number": event["ticket_number"],
            "currency": event["currency"], "cancellation_timestamp": event["cancellation_timestamp"],
            "schema_version": event["schema_version"], "decision": decision, "refund_rule_id": refund_rule_id,
            "refund_amount": refund_amount, "pins": _pins()}


def _elapsed_ms(start):
    return round((time.perf_counter() - start) * 1000, 3)


# ---------------------------------------------------------------- 5c: schema-invalid
def _reject_invalid(record, body, correlation_id, start):
    try:
        raw_id = json.loads(body).get("event_id")
    except (ValueError, AttributeError):
        raw_id = None
    event_id = raw_id if isinstance(raw_id, str) and EVENT_ID_RE.match(raw_id) else None
    key_id = event_id or record["messageId"]
    emitter.quarantine("schema", key_id, body)
    emitter.emit({"decision_id": key_id, "event_id": key_id, "correlation_id": correlation_id,
                  "decision": "REJECT", "refund_rule_id": "R-INVALID", "refund_amount": "0.00", "pins": _pins()})
    extra = {"decision": "REJECT", "refund_rule_id": "R-INVALID", "error_code": "schema",
             "duration_ms": _elapsed_ms(start)}
    if event_id:
        extra["event_id"] = event_id
    logger.info("refund.decided", extra=extra)


# ---------------------------------------------------------------- 5b-5h: a valid event
def _decide_valid(event, correlation_id, start):
    event_id = event["event_id"]
    sha = _sha(event)
    for _ in range(MAX_COMMIT_ATTEMPTS):
        # 5b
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
            rec = stored["record"]
            emitter.emit(rec)
            store.mark_emitted(event_id)
            logger.info("refund.reemitted", extra={"decision": rec["decision"], "refund_rule_id": rec["refund_rule_id"],
                                                   "duration_ms": _elapsed_ms(start)})
            return
        # 5d
        booking = REF.booking(event["ticket_number"])
        ticket = store.get_ticket(event["ticket_number"])
        # 5e
        d = decide.decide(event, ticket, booking, REF)
        rec = _record(event, correlation_id, d.decision, d.refund_rule_id, d.refund_amount)
        # 5f
        try:
            store.commit(event_id, sha, rec, event["ticket_number"], ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except store_mod.CommitConflict:
            continue
        # 5g, 5h
        emitter.emit(rec)
        store.mark_emitted(event_id)
        logger.info("refund.decided", extra={"decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                             "duration_ms": _elapsed_ms(start)})
        return
    raise store_mod.CommitConflict(event_id)


# ---------------------------------------------------------------- per record
def record_handler(record):
    record = getattr(record, "raw_event", record)
    start = time.perf_counter()
    correlation_id, minted = _correlation_id(record)
    attempt = int((record.get("attributes") or {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(list(EVENT_KEYS))
    logger.append_keys(correlation_id=correlation_id, boundary=BOUNDARY, message_id=record["messageId"],
                       attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")
    try:
        body = record["body"]
        event, error_code = contract.validate(body, VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return
        if error_code == "schema":
            _reject_invalid(record, body, correlation_id, start)
            return
        logger.append_keys(**{k: event[k] for k in EVENT_KEYS})
        contract.check_version(event, CFG.accepted_versions)
        _decide_valid(event, correlation_id, start)
    except Exception as e:
        message = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(message, extra={"error_type": type(e).__name__,
                                     "error_code": ERROR_CODES.get(type(e), "unexpected")})
        raise


# ---------------------------------------------------------------- per batch
@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = [_correlation_id(r)[0] for r in records]
    # 5a: archive every raw record before any logic
    logger.append_keys(correlation_id=cids[0] if cids else "m7-empty-batch", boundary=ARCHIVE_BOUNDARY)
    try:
        count = archive.archive_batch(firehose, CFG.archive_stream,
                                      [archive.archive_line(r, c) for r, c in zip(records, cids)])
    except archive.ArchiveError as e:
        logger.error("batch.archive_failed", extra={"error_type": type(e).__name__})
        raise
    logger.info("batch.archived", extra={"record_count": count})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
