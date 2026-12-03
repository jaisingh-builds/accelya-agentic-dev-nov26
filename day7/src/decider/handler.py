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
import contract
import decide
from config import load_config
from emit import Emitter
from log import build_logger
from ref_data import BookingNotFound, load_ref
from store import CommitConflict, Store

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"
CORRELATION_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,40}$")
MAX_COMMIT_ATTEMPTS = 3
ZERO = "0.00"
_RECORD_KEYS = ["event_id", "event_type", "pnr", "ticket_number", "message_id", "attempt"]
_ERROR_CODES = {BookingNotFound: "booking_not_found", contract.UnsupportedSchemaVersion: "version",
                CommitConflict: "commit_conflict"}

_cids = {}   # messageId -> (correlation_id, was_missing) for the batch in flight


def _correlation_id(record):
    """From the SQS message attribute only (never the body). Missing or invalid: a deterministic m7-<12 hex>."""
    value = record.get("messageAttributes", {}).get("correlation_id", {}).get("stringValue")
    if isinstance(value, str) and CORRELATION_PATTERN.match(value):
        return value, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def _pins():
    return {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256, "code_version": CFG.code_version}


def _decision_record(event, cid, decision, rule_id, amount, decision_id=None):
    return {"decision_id": decision_id or event["event_id"], "event_id": event["event_id"], "correlation_id": cid,
            "pnr": event["pnr"], "ticket_number": event["ticket_number"], "currency": event["currency"],
            "cancellation_timestamp": event["cancellation_timestamp"], "schema_version": event["schema_version"],
            "decision": decision, "refund_rule_id": rule_id, "refund_amount": amount, "pins": _pins()}


def _reject_invalid(record, cid, t0):
    """5c, schema-invalid: quarantine the raw body, record a REJECT. A data problem: decided, never retried."""
    try:
        claimed = json.loads(record.body).get("event_id")
    except (ValueError, AttributeError):
        claimed = None
    has_id = isinstance(claimed, str) and bool(EVENT_ID_PATTERN.match(claimed))
    key_id = claimed if has_id else record.message_id
    if has_id:
        logger.append_keys(event_id=claimed)           # a well-formed id is safe to log and lets the trail find it
    emitter.quarantine("schema", key_id, record.body)
    emitter.emit({"decision_id": key_id, "event_id": key_id, "correlation_id": cid, "decision": "REJECT",
                  "refund_rule_id": "R-INVALID", "refund_amount": ZERO, "pins": _pins()})
    logger.info("refund.decided", extra={"decision": "REJECT", "refund_rule_id": "R-INVALID", "error_code": "schema",
                                         "duration_ms": round((time.monotonic() - t0) * 1000, 1)})


def _process(record, cid, t0):
    event, error_code = contract.validate(record.body, VALIDATE)
    if error_code in ("not_json", "not_object"):
        logger.warning("event.rejected", extra={"error_code": error_code})
        return
    if error_code:
        _reject_invalid(record, cid, t0)
        return

    event_id = event["event_id"]
    logger.append_keys(event_id=event_id, event_type=event["event_type"], pnr=event["pnr"],
                       ticket_number=event["ticket_number"])
    contract.check_version(event, CFG.accepted_versions)

    sha = hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    for _ in range(MAX_COMMIT_ATTEMPTS):
        stored = store.get_idempotency(event_id)                                   # 5b
        if stored:
            if stored["payload_sha256"] != sha:
                conflict = _decision_record(event, cid, "MANUAL_REVIEW", "R-CONFLICT", ZERO,
                                            decision_id=f"{event_id}-conflict-{sha[:8]}")
                emitter.emit(conflict)
                logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
            elif stored["emitted"]:
                logger.info("refund.duplicate_skipped")
            else:
                emitter.emit(stored["record"])                                     # the STORED decision, never recomputed
                store.mark_emitted(event_id)
                logger.info("refund.reemitted", extra={"decision": stored["record"]["decision"],
                                                       "refund_rule_id": stored["record"]["refund_rule_id"]})
            return

        booking = REF.booking(event["ticket_number"])                              # 5d
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)                             # 5e
        out = _decision_record(event, cid, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(event_id, sha, out, event["ticket_number"], ticket["version"], d.new_state,        # 5f
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
            break
        except CommitConflict:
            continue                                                               # someone got there first: re-read
    else:
        raise CommitConflict(event_id)

    emitter.emit(out)                                                              # 5g
    store.mark_emitted(event_id)                                                   # 5h
    logger.info("refund.decided", extra={"decision": d.decision, "refund_rule_id": d.refund_rule_id,
                                         "duration_ms": round((time.monotonic() - t0) * 1000, 1)})


def record_handler(record):
    t0 = time.monotonic()
    cid, missing = _cids[record.message_id]
    attempt = int(record.attributes.approximate_receive_count)
    logger.remove_keys(_RECORD_KEYS)               # nothing from the previous record leaks into this one
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY, message_id=record.message_id, attempt=attempt)
    try:
        if missing:
            logger.warning("correlation_id.missing")
        _process(record, cid, t0)
    except Exception as exc:                       # any failure is part of the dead-letter trail, then retried
        logger.error("event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying",
                     extra={"error_type": type(exc).__name__, "error_code": _ERROR_CODES.get(type(exc), "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]
    _cids.clear()
    for rec in records:
        _cids[rec["messageId"]] = _correlation_id(rec)

    logger.append_keys(correlation_id=_cids[records[0]["messageId"]][0] if records else "m7-empty-batch")
    try:                                                                           # 5a
        archive.archive_batch(firehose, CFG.archive_stream,
                              [archive.archive_line(r, _cids[r["messageId"]][0]) for r in records])
    except archive.ArchiveError as exc:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(exc).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(records)})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
