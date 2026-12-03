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
from botocore.exceptions import BotoCoreError, ClientError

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

CID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,40}$")
COMMIT_TRIES = 3
ERROR_CODES = {ref_data.BookingNotFound: "booking_not_found", contract.UnsupportedSchemaVersion: "version",
               store_mod.CommitConflict: "commit_conflict"}


def correlation_of(raw):
    """(correlation_id, minted?) from the message attribute only, never the body."""
    cid = ((raw.get("messageAttributes") or {}).get("correlation_id") or {}).get("stringValue")
    if isinstance(cid, str) and CID_RE.match(cid):
        return cid, False
    return "m7-" + hashlib.sha256(raw["messageId"].encode()).hexdigest()[:12], True


def payload_sha(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pins():
    return {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256, "code_version": CFG.code_version}


def decision_record(event, cid, decision, refund_rule_id, refund_amount, decision_id=None):
    """The decision as emitted and stored. Identifiers and the decision only: never a name or an email."""
    return {"decision_id": decision_id or event.get("event_id"), "event_id": event.get("event_id"), "correlation_id": cid,
            "pnr": event.get("pnr"), "ticket_number": event.get("ticket_number"), "currency": event.get("currency"),
            "cancellation_timestamp": event.get("cancellation_timestamp"), "schema_version": event.get("schema_version"),
            "decision": decision, "refund_rule_id": refund_rule_id, "refund_amount": refund_amount, "pins": pins()}


# ---------------------------------------------------------------- per record
def _quarantine(raw, cid, ctx, started):
    """5c, schema-invalid: deterministic quarantine object + a REJECT R-INVALID decision. Not retried."""
    body = raw["body"]
    try:
        partial = json.loads(body)
    except ValueError:
        partial = {}
    eid = partial.get("event_id")
    key_id = eid if isinstance(eid, str) and EVENT_ID_RE.match(eid) else raw["messageId"]
    emitter.quarantine("schema", key_id, body)
    keep = {k: partial.get(k) for k in ("pnr", "ticket_number", "currency", "cancellation_timestamp", "schema_version")
            if isinstance(partial.get(k), str)}
    emitter.emit(decision_record({**keep, "event_id": key_id}, cid, "REJECT", "R-INVALID", "0.00", decision_id=key_id))
    extra = dict(ctx, decision="REJECT", refund_rule_id="R-INVALID", duration_ms=_ms(started))
    if key_id == eid:
        extra["event_id"] = eid
    logger.info("refund.decided", extra=extra)


def _ms(started):
    return round((time.perf_counter() - started) * 1000, 1)


def _decide_and_commit(ev, sha, cid, ctx, started):
    """5b -> 5h. Returns after a skip, a re-emit, a conflict or a decision; raises on anything retryable."""
    for _ in range(COMMIT_TRIES):
        prior = store.get_idempotency(ev["event_id"])                                        # 5b
        if prior is not None:
            if prior["payload_sha256"] != sha:
                emitter.emit(decision_record(ev, cid, "MANUAL_REVIEW", "R-CONFLICT", "0.00",
                                             decision_id=f"{ev['event_id']}-conflict-{sha[:8]}"))
                logger.warning("refund.conflict", extra=dict(ctx, decision="MANUAL_REVIEW", refund_rule_id="R-CONFLICT"))
            elif prior["emitted"]:
                logger.info("refund.duplicate_skipped", extra=ctx)
            else:
                emitter.emit(prior["record"])                                                # the STORED decision
                store.mark_emitted(ev["event_id"])
                logger.info("refund.reemitted", extra=dict(ctx, decision=prior["record"]["decision"],
                                                           refund_rule_id=prior["record"]["refund_rule_id"]))
            return
        booking = REF.booking(ev["ticket_number"])                                           # 5d (may raise)
        ticket = store.get_ticket(ev["ticket_number"])
        d = decide.decide(ev, ticket, booking, REF)                                          # 5e
        record = decision_record(ev, cid, d.decision, d.refund_rule_id, d.refund_amount)
        try:
            store.commit(ev["event_id"], sha, record, ev["ticket_number"], ticket["version"], d.new_state,  # 5f
                         ev["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except store_mod.CommitConflict:
            continue                                                                          # back to 5b
        emitter.emit(record)                                                                  # 5g
        store.mark_emitted(ev["event_id"])                                                    # 5h
        logger.info("refund.decided", extra=dict(ctx, decision=d.decision, refund_rule_id=d.refund_rule_id,
                                                 duration_ms=_ms(started)))
        return
    raise store_mod.CommitConflict(ev["event_id"])


def record_handler(record):
    started = time.perf_counter()
    raw = record.raw_event
    cid, minted = correlation_of(raw)
    logger.set_correlation_id(cid)
    ctx = {"boundary": BOUNDARY, "message_id": raw["messageId"],
           "attempt": int(raw.get("attributes", {}).get("ApproximateReceiveCount", "1"))}
    if minted:
        logger.warning("correlation_id.missing", extra=ctx)
    try:
        ev, error_code = contract.validate(raw["body"], VALIDATE)                            # 5c
        if error_code in ("not_json", "not_object"):
            logger.warning("event.rejected", extra=dict(ctx, error_code=error_code))
            return
        if error_code == "schema":
            _quarantine(raw, cid, ctx, started)
            return
        ctx.update(event_id=ev["event_id"], event_type=ev["event_type"], pnr=ev["pnr"], ticket_number=ev["ticket_number"])
        contract.check_version(ev, CFG.accepted_versions)
        _decide_and_commit(ev, payload_sha(ev), cid, ctx, started)
    except Exception as e:      # spec: EVERY failure leaves a trail line, then goes back to SQS (retry, then DLQ)
        last = ctx["attempt"] >= CFG.max_receive
        logger.error("event.dead_lettering" if last else "event.retrying",
                     extra=dict(ctx, error_type=type(e).__name__, error_code=ERROR_CODES.get(type(e), "unexpected")))
        raise


# ---------------------------------------------------------------- per batch
@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    records = event.get("Records", [])
    cids = {r["messageId"]: correlation_of(r)[0] for r in records}
    if records:
        logger.set_correlation_id(cids[records[0]["messageId"]])        # batch lines: the first record's id
    lines = [archive.archive_line(r, cids[r["messageId"]]) for r in records]
    try:
        archive.archive_batch(firehose, CFG.archive_stream, lines)                           # 5a
    except (archive.ArchiveError, ClientError, BotoCoreError) as e:
        logger.error("batch.archive_failed", extra={"boundary": ARCHIVE_BOUNDARY, "error_type": type(e).__name__,
                                                    "record_count": len(records)})
        raise
    logger.info("batch.archived", extra={"boundary": ARCHIVE_BOUNDARY, "record_count": len(records)})

    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
