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

CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_OK = re.compile(r"^[A-Za-z0-9-]{1,40}$")
EVENT_KEYS = ("event_id", "event_type", "pnr", "ticket_number")
MAX_COMMITS = 3
ERROR_CODES = {"BookingNotFound": "booking_not_found", "UnsupportedSchemaVersion": "version",
               "CommitConflict": "commit_conflict"}

PROCESSOR = SqsFifoPartialProcessor(skip_group_on_error=True)
PROCESSOR.raise_on_entire_batch_failure = False


def _correlation_id(record):
    cid = ((record.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue")
    if cid and CID_OK.fullmatch(cid):
        return cid, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def _sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _str(event, key):
    value = event.get(key)
    return value if isinstance(value, str) else None


def _record(event, cid, decision, rule_id, amount, decision_id=None):
    return {"decision_id": decision_id or event.get("event_id"), "event_id": _str(event, "event_id"),
            "correlation_id": cid, "pnr": _str(event, "pnr"), "ticket_number": _str(event, "ticket_number"),
            "currency": _str(event, "currency"), "cancellation_timestamp": _str(event, "cancellation_timestamp"),
            "schema_version": _str(event, "schema_version"), "decision": decision, "refund_rule_id": rule_id,
            "refund_amount": amount,
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                     "code_version": CFG.code_version}}


def _decided(record, started):
    logger.info("refund.decided", extra={"decision": record["decision"], "refund_rule_id": record["refund_rule_id"],
                                         "duration_ms": round((time.perf_counter() - started) * 1000, 1)})


def _reject_invalid(record, cid, started):
    try:
        raw = json.loads(record["body"])
    except ValueError:
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    event_id = _str(raw, "event_id")
    valid_id = bool(event_id and EVENT_ID_OK.fullmatch(event_id))
    key_id = event_id if valid_id else record["messageId"]
    if valid_id:
        logger.append_keys(event_id=event_id)
    emitter.quarantine("schema", key_id, record["body"])
    rec = _record(raw, cid, "REJECT", "R-INVALID", "0.00", decision_id=key_id)
    emitter.emit(rec)
    _decided(rec, started)


def _decide_once(event, sha, cid, started):
    """One pass of 5b-5h. Returns True when done, False when the commit lost a race (go back to 5b)."""
    event_id = event["event_id"]
    seen = store.get_idempotency(event_id)
    if seen:
        if seen["payload_sha256"] != sha:
            emitter.emit(_record(event, cid, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                 decision_id=f"{event_id}-conflict-{sha[:8]}"))
            logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
        elif seen["emitted"]:
            logger.info("refund.duplicate_skipped")
        else:
            emitter.emit(seen["record"])
            store.mark_emitted(event_id)
            logger.info("refund.reemitted", extra={"decision": seen["record"]["decision"],
                                                   "refund_rule_id": seen["record"]["refund_rule_id"]})
        return True
    booking = REF.booking(event["ticket_number"])
    ticket = store.get_ticket(event["ticket_number"])
    d = decide.decide(event, ticket, booking, REF)
    rec = _record(event, cid, d.decision, d.refund_rule_id, d.refund_amount)
    try:
        store.commit(event_id, sha, rec, event["ticket_number"], ticket["version"], d.new_state,
                     event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
    except store_mod.CommitConflict:
        return False
    emitter.emit(rec)
    store.mark_emitted(event_id)
    _decided(rec, started)
    return True


def record_handler(record):
    started = time.perf_counter()
    cid, minted = _correlation_id(record)
    attempt = int(record.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(list(EVENT_KEYS))
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY, message_id=record["messageId"], attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")
    try:
        event, error_code = contract.validate(record["body"], VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return
        if error_code == "schema":
            _reject_invalid(record, cid, started)
            return
        logger.append_keys(**{k: event[k] for k in EVENT_KEYS})
        contract.check_version(event, CFG.accepted_versions)
        sha = _sha(event)
        for _ in range(MAX_COMMITS):
            if _decide_once(event, sha, cid, started):
                return
        raise store_mod.CommitConflict(event["event_id"])
    except Exception as exc:
        name = type(exc).__name__
        logger.error("event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying",
                     extra={"error_type": name, "error_code": ERROR_CODES.get(name, "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    if records:
        logger.append_keys(correlation_id=_correlation_id(records[0])[0])
    logger.append_keys(boundary=ARCHIVE_BOUNDARY)
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream,
                                  [archive.archive_line(r, _correlation_id(r)[0]) for r in records])
    except archive.ArchiveError as exc:
        logger.error("batch.archive_failed", extra={"error_type": type(exc).__name__, "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"record_count": n})
    return process_partial_response(event=event, record_handler=record_handler, processor=PROCESSOR, context=context)
