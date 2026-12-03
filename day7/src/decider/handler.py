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
import ref_data
from config import load_config
from decide import decide
from emit import Emitter
from log import build_logger
from store import CommitConflict, Store

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn, CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)
BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"

CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_OK = re.compile(r"^[A-Za-z0-9-]{1,40}$")
MAX_COMMITS = 3
RECORD_KEYS = ["correlation_id", "boundary", "message_id", "attempt", "event_id", "event_type", "pnr", "ticket_number"]
ERROR_CODES = {"BookingNotFound": "booking_not_found", "UnsupportedSchemaVersion": "version",
               "CommitConflict": "commit_conflict"}


def _correlation_id(raw):
    """(cid, minted). From the SQS message attribute only, never from the body; minted ids are deterministic."""
    cid = ((raw.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue") or ""
    if CID_OK.fullmatch(cid):
        return cid, False
    return "m7-" + hashlib.sha256(raw["messageId"].encode()).hexdigest()[:12], True


def _payload_sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _record(event, cid, decision, rule_id, amount, decision_id=None):
    return {"decision_id": decision_id or event.get("event_id"), "event_id": event.get("event_id"), "correlation_id": cid,
            "pnr": event.get("pnr"), "ticket_number": event.get("ticket_number"), "currency": event.get("currency"),
            "cancellation_timestamp": event.get("cancellation_timestamp"), "schema_version": event.get("schema_version"),
            "decision": decision, "refund_rule_id": rule_id, "refund_amount": amount,
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256,
                     "code_version": CFG.code_version}}


def _quarantine_invalid(record, cid, started):
    """5c, schema-invalid: quarantine the raw body, decide REJECT R-INVALID. Bad data is decided, never retried."""
    try:
        parsed = json.loads(record.body)
    except ValueError:
        parsed = {}
    event_id = parsed.get("event_id") if isinstance(parsed.get("event_id"), str) else ""
    valid_id = bool(EVENT_ID_OK.fullmatch(event_id))
    emitter.quarantine("schema", event_id if valid_id else record.message_id, record.body)
    emitter.emit(_record({**parsed, "event_id": event_id if valid_id else record.message_id}, cid,
                         "REJECT", "R-INVALID", "0.00"))
    extra = {"decision": "REJECT", "refund_rule_id": "R-INVALID", "error_code": "schema", "duration_ms": _ms(started)}
    if valid_id:
        extra["event_id"] = event_id
    logger.info("refund.decided", extra=extra)


def _ms(started):
    return round((time.perf_counter() - started) * 1000, 1)


def _decide_and_commit(event, sha, cid, started):
    """5b -> 5f, retried from 5b on a commit conflict. Returns the committed record, or None if 5b ended it."""
    event_id = event["event_id"]
    for _ in range(MAX_COMMITS):
        found = store.get_idempotency(event_id)
        if found and found["payload_sha256"] != sha:
            emitter.emit(_record(event, cid, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                 decision_id=f"{event_id}-conflict-{sha[:8]}"))
            logger.warning("refund.conflict", extra={"decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
            return None
        if found and found["emitted"]:
            logger.info("refund.duplicate_skipped")
            return None
        if found:
            emitter.emit(found["record"])
            store.mark_emitted(event_id)
            logger.info("refund.reemitted", extra={"decision": found["record"]["decision"],
                                                   "refund_rule_id": found["record"]["refund_rule_id"]})
            return None
        booking = REF.booking(event["ticket_number"])
        ticket = store.get_ticket(event["ticket_number"])
        d = decide(event, ticket, booking, REF)
        record = _record(event, cid, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(event_id, sha, record, event["ticket_number"], ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
            return record
        except CommitConflict:
            continue
    raise CommitConflict(event_id)


def record_handler(record):
    """Powertools calls this as record_handler(record=SQSRecord)."""
    started = time.perf_counter()
    raw = record.raw_event
    cid, minted = _correlation_id(raw)
    attempt = int(raw.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(RECORD_KEYS)
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY, message_id=record.message_id, attempt=attempt)
    try:
        if minted:
            logger.warning("correlation_id.missing")
        event, error_code = contract.validate(record.body, VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return
        if error_code == "schema":
            _quarantine_invalid(record, cid, started)
            return
        logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                           ticket_number=event["ticket_number"])
        contract.check_version(event, CFG.accepted_versions)
        committed = _decide_and_commit(event, _payload_sha(event), cid, started)
        if committed is None:
            return
        emitter.emit(committed)
        store.mark_emitted(event["event_id"])
        logger.info("refund.decided", extra={"decision": committed["decision"],
                                             "refund_rule_id": committed["refund_rule_id"], "duration_ms": _ms(started)})
    except Exception as e:
        name = type(e).__name__
        logger.error("event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying",
                     extra={"error_type": name, "error_code": ERROR_CODES.get(name, "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = [_correlation_id(r)[0] for r in records]
    if records:
        logger.append_keys(correlation_id=cids[0])
    try:
        n = archive.archive_batch(firehose, CFG.archive_stream,
                                  [archive.archive_line(r, c) for r, c in zip(records, cids)])
    except Exception as e:                       # ArchiveError, or a Firehose ClientError: log it, never swallow it
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": n})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
