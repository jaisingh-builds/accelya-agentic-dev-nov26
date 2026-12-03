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
from aws_lambda_powertools.utilities.data_classes.sqs_event import SQSRecord

import archive
import config
import contract
import decide as decide_mod
import emit
import log
import ref_data
import store as store_mod
from ref_data import BookingNotFound
from store import CommitConflict

# ---------------------------------------------------------------------------
# Module-level singletons (tests replace firehose, store, emitter directly)
# ---------------------------------------------------------------------------
CFG = config.load_config()
logger = log.build_logger(CFG.service, CFG.learner_id, CFG.code_version)

firehose = boto3.client("firehose", region_name="us-east-1")
_ddb = boto3.client("dynamodb", region_name="us-east-1")
_sns = boto3.client("sns", region_name="us-east-1")
_s3 = boto3.client("s3", region_name="us-east-1")

store = store_mod.Store(_ddb, CFG.idempotency_table, CFG.ticket_table)
emitter = emit.Emitter(firehose, _sns, _s3, CFG.decisions_stream, CFG.topic_arn, CFG.bucket)

VALIDATE = contract.load_validator(CFG.schema_path)
REF = ref_data.load_ref(CFG.ref_dir)

BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
_CID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_EID_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _error_code(exc: Exception) -> str:
    if isinstance(exc, BookingNotFound):
        return "booking_not_found"
    if isinstance(exc, CommitConflict):
        return "commit_conflict"
    if isinstance(exc, contract.UnsupportedSchemaVersion):
        return "version"
    return "unexpected"


def _correlation_id(record: dict) -> tuple[str, bool]:
    """Return (cid, minted). minted=True means we generated a fallback."""
    attrs = record.get("messageAttributes", {})
    raw = attrs.get("correlation_id", {}).get("stringValue", "")
    if raw and _CID_RE.match(raw):
        return raw, False
    minted = "m7-" + _sha256(record["messageId"])[:12]
    return minted, True


# ---------------------------------------------------------------------------
# record_handler — called per SQS record by the partial processor
# ---------------------------------------------------------------------------

def record_handler(record: SQSRecord):
    raw = record if isinstance(record, dict) else record._data
    body = raw["body"]
    message_id = raw["messageId"]
    attempt = int(raw.get("attributes", {}).get("ApproximateReceiveCount", 1))

    cid, minted = _correlation_id(raw)

    logger.append_keys(correlation_id=cid, boundary=BOUNDARY,
                       message_id=message_id, attempt=attempt)

    if minted:
        logger.warning("correlation_id.missing", extra={"message_id": message_id})

    start_ms = time.monotonic() * 1000

    try:
        # 5c — validate
        event, error_code = contract.validate(body, VALIDATE)

        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra={"error_code": error_code})
            return  # non-retryable, no event_id

        if error_code == "schema":
            # Quarantine: use event_id if parseable and valid, else messageId
            try:
                raw_event = json.loads(body)
                eid_candidate = raw_event.get("event_id", "")
            except Exception:
                eid_candidate = ""
            key_id = eid_candidate if _EID_RE.match(str(eid_candidate)) else message_id

            emitter.quarantine("schema", key_id, body)
            invalid_record = {
                "decision_id": key_id,
                "event_id": key_id,
                "correlation_id": cid,
                "pnr": "",
                "ticket_number": "",
                "currency": "",
                "cancellation_timestamp": "",
                "schema_version": "",
                "decision": "REJECT",
                "refund_rule_id": "R-INVALID",
                "refund_amount": "0.00",
                "pins": {
                    "rules_sha256": REF.rules_sha256,
                    "ref_data_sha256": REF.ref_data_sha256,
                    "code_version": CFG.code_version,
                },
            }
            emitter.emit(invalid_record)
            duration_ms = int(time.monotonic() * 1000 - start_ms)
            logger.info("refund.decided", extra={
                "decision": "REJECT",
                "refund_rule_id": "R-INVALID",
                "duration_ms": duration_ms,
            })
            return

        # event is valid — enrich logger context
        contract.check_version(event, CFG.accepted_versions)  # raises UnsupportedSchemaVersion

        event_id = event["event_id"]
        event_type = event["event_type"]
        pnr = event["pnr"]
        ticket_number = event["ticket_number"]
        cancellation_timestamp = event["cancellation_timestamp"]
        schema_version = event["schema_version"]
        currency = event["currency"]

        logger.append_keys(event_id=event_id, event_type=event_type,
                           pnr=pnr, ticket_number=ticket_number)

        sha = _sha256(json.dumps(event, sort_keys=True, separators=(",", ":")))

        # 5b — idempotency check (loop for commit retries)
        for attempt_commit in range(3):
            idem = store.get_idempotency(event_id)

            if idem is not None:
                if idem["payload_sha256"] != sha:
                    # conflict — different payload for same event_id
                    conflict_id = f"{event_id}-conflict-{sha[:8]}"
                    conflict_record = {
                        "decision_id": conflict_id,
                        "event_id": event_id,
                        "correlation_id": cid,
                        "pnr": pnr,
                        "ticket_number": ticket_number,
                        "currency": currency,
                        "cancellation_timestamp": cancellation_timestamp,
                        "schema_version": schema_version,
                        "decision": "MANUAL_REVIEW",
                        "refund_rule_id": "R-CONFLICT",
                        "refund_amount": "0.00",
                        "pins": {
                            "rules_sha256": REF.rules_sha256,
                            "ref_data_sha256": REF.ref_data_sha256,
                            "code_version": CFG.code_version,
                        },
                    }
                    emitter.emit(conflict_record)
                    logger.warning("refund.conflict", extra={
                        "decision_id": conflict_id,
                        "refund_rule_id": "R-CONFLICT",
                    })
                    return

                if idem["emitted"]:
                    logger.info("refund.duplicate_skipped")
                    return

                # stored but not emitted — re-emit stored decision (never recompute)
                stored_record = idem["record"]
                emitter.emit(stored_record)
                store.mark_emitted(event_id)
                duration_ms = int(time.monotonic() * 1000 - start_ms)
                logger.info("refund.reemitted", extra={
                    "decision": stored_record.get("decision"),
                    "refund_rule_id": stored_record.get("refund_rule_id"),
                    "duration_ms": duration_ms,
                })
                return

            # 5d — load booking and ticket state
            booking = REF.booking(ticket_number)   # raises BookingNotFound
            ticket = store.get_ticket(ticket_number)

            # 5e — decide
            d = decide_mod.decide(event, ticket, booking, REF)

            # Build decision record (no passenger_name, no contact_email, no fare/refund amounts in log)
            decision_record = {
                "decision_id": event_id,
                "event_id": event_id,
                "correlation_id": cid,
                "pnr": pnr,
                "ticket_number": ticket_number,
                "currency": currency,
                "cancellation_timestamp": cancellation_timestamp,
                "schema_version": schema_version,
                "decision": d.decision,
                "refund_rule_id": d.refund_rule_id,
                "refund_amount": d.refund_amount,
                "pins": {
                    "rules_sha256": REF.rules_sha256,
                    "ref_data_sha256": REF.ref_data_sha256,
                    "code_version": CFG.code_version,
                },
            }

            # 5f — commit (atomic: idempotency + ticket state)
            try:
                store.commit(
                    event_id, sha, decision_record,
                    ticket_number, ticket["version"],
                    d.new_state, cancellation_timestamp,
                    advance=(d.refund_rule_id != "R-STALE"),
                )
                break  # commit succeeded — exit retry loop
            except CommitConflict:
                if attempt_commit >= 2:
                    raise  # exhausted 3 tries — surface to SQS
                # else loop back to 5b with fresh read
        else:
            # Should not be reached, but guard against loop fall-through
            raise CommitConflict(event_id)

        # 5g — emit decision
        emitter.emit(decision_record)
        # 5h — mark emitted
        store.mark_emitted(event_id)

        duration_ms = int(time.monotonic() * 1000 - start_ms)
        logger.info("refund.decided", extra={
            "decision": d.decision,
            "refund_rule_id": d.refund_rule_id,
            "duration_ms": duration_ms,
        })

    except Exception as exc:
        error_code = _error_code(exc)
        trail_msg = "event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying"
        logger.error(trail_msg, extra={
            "error_type": type(exc).__name__,
            "error_code": error_code,
        }, exc_info=False)
        raise


# ---------------------------------------------------------------------------
# handler — Lambda entry point
# ---------------------------------------------------------------------------

@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event["Records"]

    # 5a — archive the raw batch FIRST
    first_cid, _ = _correlation_id(records[0]) if records else ("unknown", False)
    lines = [archive.archive_line(r, first_cid) for r in records]
    try:
        count = archive.archive_batch(firehose, CFG.archive_stream, lines)
        logger.info("batch.archived", extra={
            "record_count": count,
            "boundary": "lambda(refund_decider)->firehose(refund_archive)",
            "correlation_id": first_cid,
        })
    except archive.ArchiveError as exc:
        logger.error("batch.archive_failed", extra={
            "error_type": type(exc).__name__,
            "boundary": "lambda(refund_decider)->firehose(refund_archive)",
            "correlation_id": first_cid,
        })
        raise

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(
        event=event,
        record_handler=record_handler,
        processor=processor,
        context=context,
    )
