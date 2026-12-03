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
import emit
import log
import ref_data
from config import load_config
from store import CommitConflict, Store

CFG = load_config()
logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = emit.Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn,
                       CFG.bucket)
VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
ARCHIVE_BOUNDARY = "lambda(refund_decider)->firehose(refund_archive)"
CID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,40}$")
COMMIT_TRIES = 3
ZERO = "0.00"

# Keys that belong to one record's event: removed before the next record so they never leak onto its lines.
_EVENT_KEYS = ["event_id", "event_type", "pnr", "ticket_number"]

# Exception class -> error_code on the dead-letter trail. Anything else is "unexpected".
_ERROR_CODES = {
    ref_data.BookingNotFound: "booking_not_found",
    contract.UnsupportedSchemaVersion: "version",
    CommitConflict: "commit_conflict",
}


# ---------------------------------------------------------------- helpers

def _correlation_id(record):
    """From the SQS message attribute, never from the body. Returns (id, minted). A minted id is deterministic,
    so every attempt of the same message carries the same id and the trail still joins up."""
    value = (record.get("messageAttributes") or {}).get("correlation_id", {}).get("stringValue")
    if isinstance(value, str) and CID_PATTERN.match(value):
        return value, False
    return "m7-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def _payload_sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _error_code(err):
    for cls, code in _ERROR_CODES.items():
        if isinstance(err, cls):
            return code
    return "unexpected"


def _record(event, correlation_id, decision, refund_rule_id, refund_amount, decision_id=None):
    """The decision record (Firehose decisions/ and SNS). Identifiers, the outcome and its pins: never a name or email."""
    return {
        "decision_id": decision_id or event.get("event_id"),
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


def _ms_since(start):
    return round((time.perf_counter() - start) * 1000, 1)


# ---------------------------------------------------------------- per record

def _quarantine_invalid(record, correlation_id, started):
    """5c, schema-invalid: a data problem. Quarantine the body, decide REJECT R-INVALID, never retry."""
    try:
        parsed = json.loads(record["body"])
    except ValueError:
        parsed = {}
    candidate = parsed.get("event_id") if isinstance(parsed, dict) else None
    key_id = candidate if isinstance(candidate, str) and EVENT_ID_PATTERN.match(candidate) else record["messageId"]
    emitter.quarantine("schema", key_id, record["body"])
    # Only identifiers that are well-formed strings go into the record; an invalid event's fields are not trusted.
    safe = {k: v for k, v in (parsed if isinstance(parsed, dict) else {}).items()
            if k in ("pnr", "ticket_number", "currency", "cancellation_timestamp", "schema_version")
            and isinstance(v, str)}
    safe["event_id"] = key_id
    emitter.emit(_record(safe, correlation_id, "REJECT", "R-INVALID", ZERO))
    logger.info("refund.decided", event_id=key_id, decision="REJECT", refund_rule_id="R-INVALID",
                error_code="schema", duration_ms=_ms_since(started))


def _decide_valid(event, correlation_id, started):
    """5b -> 5h for a valid event. Returns after logging exactly one outcome line; raises for anything retryable."""
    event_id, ticket_number = event["event_id"], event["ticket_number"]
    sha = _payload_sha(event)

    for _ in range(COMMIT_TRIES):
        # 5b idempotency
        prior = store.get_idempotency(event_id)
        if prior is not None:
            if prior["payload_sha256"] != sha:
                emitter.emit(_record(event, correlation_id, "MANUAL_REVIEW", "R-CONFLICT", ZERO,
                                     decision_id=f"{event_id}-conflict-{sha[:8]}"))
                logger.warning("refund.conflict", decision="MANUAL_REVIEW", refund_rule_id="R-CONFLICT")
                return
            if prior["emitted"]:
                logger.info("refund.duplicate_skipped", refund_rule_id=prior["record"].get("refund_rule_id"))
                return
            emitter.emit(prior["record"])                       # the STORED decision, never recomputed
            store.mark_emitted(event_id)
            logger.info("refund.reemitted", decision=prior["record"].get("decision"),
                        refund_rule_id=prior["record"].get("refund_rule_id"))
            return

        # 5d load: the booking is the truth (BookingNotFound is retryable), then the ticket's current state
        booking = REF.booking(ticket_number)
        ticket = store.get_ticket(ticket_number)

        # 5e decide (pure)
        d = decide.decide(event, ticket, booking, REF)
        record = _record(event, correlation_id, d.decision, d.refund_rule_id, d.refund_amount)

        # 5f commit: idempotency record + ticket move, both or neither
        try:
            store.commit(event_id, sha, record, ticket_number, ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except CommitConflict:
            continue                                            # someone got there first: back to 5b
        break
    else:
        raise CommitConflict(event_id)

    # 5g emit, 5h mark
    emitter.emit(record)
    store.mark_emitted(event_id)
    logger.info("refund.decided", decision=d.decision, refund_rule_id=d.refund_rule_id,
                duration_ms=_ms_since(started))


def record_handler(record):
    started = time.perf_counter()
    correlation_id, minted = _correlation_id(record.raw_event)
    attempt = int(record.raw_event.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    logger.remove_keys(_EVENT_KEYS)
    logger.append_keys(correlation_id=correlation_id, boundary=BOUNDARY, message_id=record.message_id,
                       attempt=attempt)
    if minted:
        logger.warning("correlation_id.missing")

    try:
        # 5c validate
        event, error_code = contract.validate(record.body, VALIDATE)
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", error_code=error_code)
            return
        if error_code:
            _quarantine_invalid(record.raw_event, correlation_id, started)
            return
        logger.append_keys(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"],
                           ticket_number=event["ticket_number"])
        contract.check_version(event, CFG.accepted_versions)
        _decide_valid(event, correlation_id, started)
    except Exception as err:
        message = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(message, error_type=type(err).__name__, error_code=_error_code(err))
        raise


# ---------------------------------------------------------------- per batch

@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])

    # 5a archive every raw record first; the batch lines carry the first record's correlation id
    first_cid = _correlation_id(records[0])[0] if records else "m7-empty-batch"
    logger.append_keys(correlation_id=first_cid, boundary=ARCHIVE_BOUNDARY)
    try:
        lines = [archive.archive_line(rec, _correlation_id(rec)[0]) for rec in records]
        count = archive.archive_batch(firehose, CFG.archive_stream, lines)
    except Exception as err:
        logger.error("batch.archive_failed", error_type=type(err).__name__, record_count=len(records))
        raise
    logger.info("batch.archived", record_count=count)

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor,
                                    context=context)
