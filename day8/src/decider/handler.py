"""Lambda refund-decider: hop 5 of docs/REFERENCE_ARCHITECTURE.md, steps 5a-5h, with the Module 8 model in step 5e.

Per batch:   5a archive every raw record (Firehose) before any logic; a failure returns the whole batch.
Per record (SqsFifoPartialProcessor, skip_group_on_error: a failed record holds back the rest of its PNR only):
  5c validate   not JSON / not an object -> event.rejected (no decision possible: no event_id to key it on)
                schema fails             -> quarantine/<reason>/<id>.json + decision REJECT R-INVALID
                unsupported version      -> raise (deployment problem: retry, then DLQ)
  5b idempotency  same event_id + same payload hash: emitted -> refund.duplicate_skipped; not emitted -> re-emit STORED
                  same event_id + different hash -> MANUAL_REVIEW R-CONFLICT (+ refund.conflict WARNING)
  5d load         booking (BookingNotFound -> raise: retryable) and ticket state
  5e decide       decide.decide(): pure. Then, ONLY if it says APPROVE (risk.should_score), assess():
                    features = risk.features(event, booking, d.refund_amount, REF)
                    scorer.score(features, remaining_ms())  ->  risk.recommend(score, REF.policy["risk_bands"])
                        log INFO    inference.scored  + emf.metric_fields(recommendation, score's model_version, ...)
                    ModelUnavailable        ->  recommendation "no_model"
                        log WARNING inference.failed  + error_type, error_code + emf.metric_fields("no_model",
                                                        CFG.model_version, e.inference_ms, ...)
                    emitter.inference(record): event_id, correlation_id, model_version, features, score (None if
                        no_model), recommendation, inference_ms, error_code (only if no_model), code_version
                    d = risk.apply(d, recommendation)     (a hold also moves the ticket to REVIEW in 5f)
                  ONE model call per record: if a commit conflict sends the record round the loop again, decide()
                  still says the same APPROVE AND the features are unchanged, process() reuses the first assessment
                  (given, not in assess()). Three time paths (given): enough time to score and commit -> score;
                  time to commit only -> scorer raises deadline -> R-NOMODEL; under COMMIT_RESERVE_MS left before
                  5d -> raise OutOfTime: the record (and the rest of its PNR group) goes back to SQS, FIFO kept.
                  A committed replay never reaches 5e at all: 5b returns the STORED decision and its score.
                  The decision record gets pins.model_version (CFG.model_version) and, when assessed,
                  "risk": {"recommendation": ..., "score": ...}. refund.decided gets recommendation when assessed.
                  Never log the features, the score or an amount (contract v1.3).
  5f commit       one transaction: idempotency Put + ticket Update/ConditionCheck; CommitConflict -> back to 5b (3 tries)
  5g emit         decision record -> Firehose decisions/, notification -> SNS
  5h mark         emitted = true
Every failure that will be retried is logged ERROR with attempt, error_type and error_code: event.retrying, or
event.dead_lettering on the attempt that equals maxReceiveCount. That is the dead-letter trail, from logs alone.
"""
import hashlib
import json
import time
import re

import boto3
from aws_lambda_powertools.utilities.batch import SqsFifoPartialProcessor, process_partial_response

from archive import ArchiveError, archive_batch, archive_line
from config import load_config
import emf
import risk
from contract import UnsupportedSchemaVersion, check_version, load_validator, validate
from decide import decide
from emit import Emitter
from log import build_logger
from ref_data import BookingNotFound, load_ref
from scorer import ModelUnavailable, Scorer, client_config
from store import CommitConflict, Store

CFG = load_config()
logger = build_logger(CFG.service, CFG.learner_id, CFG.code_version)
firehose = boto3.client("firehose")
store = Store(boto3.client("dynamodb"), CFG.idempotency_table, CFG.ticket_table)
emitter = Emitter(firehose, boto3.client("sns"), boto3.client("s3"), CFG.decisions_stream, CFG.topic_arn, CFG.bucket,
                  CFG.inference_stream)
scorer = Scorer(boto3.client("sagemaker-runtime", config=client_config(CFG.model_timeout_ms)), CFG.model_endpoint,
                CFG.model_version, CFG.model_timeout_ms)
VALIDATE = load_validator(CFG.schema_path)
REF = load_ref(CFG.ref_dir)
BOUNDARY = "sqs(refund_events)->lambda(refund_decider)"
CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_OK = re.compile(r"^[A-Za-z0-9-]{1,40}$")
COMMIT_TRIES = 3
class OutOfTime(Exception):
    """Too little function time left to commit even a fallback: retry the record rather than half-do it."""


COMMIT_RESERVE_MS = 5000       # the same reserve scorer.py keeps: enough for 5f-5h
ERROR_CODES = {BookingNotFound: "booking_not_found", UnsupportedSchemaVersion: "version", CommitConflict: "commit_conflict",
               OutOfTime: "out_of_time"}


def correlation_id(record):
    cid = record.get("messageAttributes", {}).get("correlation_id", {}).get("stringValue", "")
    if CID_OK.match(cid or ""):
        return cid, False
    # derived, not random: the archive line and the log lines of this message get the same minted id
    return "m8-" + hashlib.sha256(record["messageId"].encode()).hexdigest()[:12], True


def payload_sha256(event):
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def base_record(event, cid):
    return {"decision_id": event["event_id"], "event_id": event["event_id"], "correlation_id": cid,
            "pnr": event["pnr"], "ticket_number": event["ticket_number"], "currency": event["currency"],
            "cancellation_timestamp": event["cancellation_timestamp"], "schema_version": event["schema_version"],
            "pins": {"rules_sha256": REF.rules_sha256, "ref_data_sha256": REF.ref_data_sha256, "code_version": CFG.code_version,
                     "model_version": CFG.model_version}}


def log_decided(record, keys, started):
    extra = {"recommendation": record["risk"]["recommendation"]} if "risk" in record else {}
    logger.info("refund.decided", extra={**keys, "decision": record["decision"], "refund_rule_id": record["refund_rule_id"],
                                         "duration_ms": round((time.monotonic() - started) * 1000, 1), **extra})


CTX = None                          # the Lambda context of the current invocation (set in handler())


def remaining_ms():
    """Milliseconds this invocation has left, or None outside Lambda (tests without a context)."""
    return CTX.get_remaining_time_in_millis() if CTX is not None and hasattr(CTX, "get_remaining_time_in_millis") else None


def assess(event, booking, d, cid, keys):
    """5e, Module 8: score an APPROVE. Returns (the final Decision, the "risk" block for the decision record).
    Lab 4: write it from the module docstring (step 5e). scorer, emitter, emf, risk and REF are ready to use."""
    feats = risk.features(event, booking, d.refund_amount, REF)
    ts_ms = int(time.time() * 1000)
    try:
        answer = scorer.score(feats, remaining_ms())
    except ModelUnavailable as e:
        # a missing model is a HOLD, never a retry and never an approval: R-NOMODEL, with its own failure line
        recommendation, score, model_version, took, error_code = "no_model", None, CFG.model_version, e.inference_ms, e.code
        logger.warning("inference.failed", extra={
            **keys, **emf.metric_fields(recommendation, model_version, took, CFG.metrics_namespace, ts_ms),
            "error_type": e.error_type, "error_code": e.code})
    else:
        recommendation = risk.recommend(answer.score, REF.policy["risk_bands"])
        score, model_version, took, error_code = answer.score, answer.model_version, answer.inference_ms, None
        logger.info("inference.scored", extra={
            **keys, **emf.metric_fields(recommendation, model_version, took, CFG.metrics_namespace, ts_ms)})
    # features and score go to S3 (inference/) for audit and retraining: never to the logs
    record = {"event_id": event["event_id"], "correlation_id": cid, "model_version": model_version, "features": feats,
              "score": score, "recommendation": recommendation, "inference_ms": round(took, 1),
              "code_version": CFG.code_version}
    if error_code:
        record["error_code"] = error_code
    emitter.inference(record)
    return risk.apply(d, recommendation), {"recommendation": recommendation, "score": score}


def process(record, cid, keys, started):
    event, error = validate(record["body"], VALIDATE)
    if error in ("not_json", "not_object"):
        logger.warning("event.rejected", extra={**keys, "error_code": error})
        return
    if error:
        raw = json.loads(record["body"])
        eid = raw.get("event_id") if isinstance(raw.get("event_id"), str) and EVENT_ID_OK.match(raw["event_id"]) else None
        key_id = eid or record["messageId"]
        emitter.quarantine("schema", key_id, record["body"])
        rec = {"decision_id": key_id, "event_id": eid, "correlation_id": cid, "decision": "REJECT",
               "refund_rule_id": "R-INVALID", "refund_amount": "0.00", "reason": "schema",
               "pins": {"code_version": CFG.code_version}}
        emitter.emit(rec)
        log_decided(rec, {**keys, **({"event_id": eid} if eid else {})}, started)
        return
    keys.update(event_id=event["event_id"], event_type=event["event_type"], pnr=event["pnr"], ticket_number=event["ticket_number"])
    check_version(event, CFG.accepted_versions)
    sha = payload_sha256(event)

    first_assessment = None     # (decide()'s APPROVE, its features, final decision, risk block): one call per record
    for _ in range(COMMIT_TRIES):
        # 5b
        done = store.get_idempotency(event["event_id"])
        if done:
            if done["payload_sha256"] != sha:
                rec = {**base_record(event, cid), "decision_id": f"{event['event_id']}-conflict-{sha[:8]}",
                       "decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT", "refund_amount": "0.00",
                       "payload_sha256": sha, "stored_payload_sha256": done["payload_sha256"]}
                emitter.emit(rec)
                logger.warning("refund.conflict", extra={**keys, "decision": "MANUAL_REVIEW", "refund_rule_id": "R-CONFLICT"})
                return
            if done["emitted"]:
                logger.info("refund.duplicate_skipped", extra={**keys, "decision": done["record"]["decision"],
                                                               "refund_rule_id": done["record"]["refund_rule_id"]})
                return
            emitter.emit(done["record"])                       # the STORED decision: never recomputed
            store.mark_emitted(event["event_id"])
            logger.info("refund.reemitted", extra={**keys, "decision": done["record"]["decision"],
                                                   "refund_rule_id": done["record"]["refund_rule_id"]})
            return
        # time check: if even a fallback can't be committed and emitted, give the record back to SQS
        left = remaining_ms()
        if left is not None and left < COMMIT_RESERVE_MS:
            raise OutOfTime(f"{left} ms left")
        # 5d
        booking = REF.booking(event["ticket_number"])
        ticket = store.get_ticket(event["ticket_number"])
        # 5e
        d = decide(event, ticket, booking, REF)
        assessed = None
        if risk.should_score(d):
            feats = risk.features(event, booking, d.refund_amount, REF)
            if first_assessment and first_assessment[:2] == (d, feats):  # conflict retry, same APPROVE, same inputs
                d, assessed = first_assessment[2], first_assessment[3]
            else:
                approve = d
                d, assessed = assess(event, booking, d, cid, keys)
                first_assessment = (approve, feats, d, assessed)
        rec = {**base_record(event, cid), "decision": d.decision, "refund_rule_id": d.refund_rule_id,
               "refund_amount": d.refund_amount}
        if assessed:
            rec["risk"] = assessed
        # 5f
        try:
            store.commit(event["event_id"], sha, rec, event["ticket_number"], ticket["version"], d.new_state,
                         event["cancellation_timestamp"], advance=d.refund_rule_id != "R-STALE")
        except CommitConflict:
            continue
        # 5g, 5h
        emitter.emit(rec)
        store.mark_emitted(event["event_id"])
        log_decided(rec, keys, started)
        return
    raise CommitConflict(event["event_id"])


def record_handler(record):
    started = time.monotonic()
    cid, minted = correlation_id(record)
    logger.append_keys(correlation_id=cid, boundary=BOUNDARY)
    attempt = int(record.get("attributes", {}).get("ApproximateReceiveCount", "1"))
    keys = {"message_id": record["messageId"], "attempt": attempt}
    if minted:
        logger.warning("correlation_id.missing", extra=keys)
    try:
        process(record, cid, keys, started)
    except Exception as e:
        last = attempt >= CFG.max_receive
        logger.error("event.dead_lettering" if last else "event.retrying",
                     extra={**keys, "error_type": type(e).__name__, "error_code": ERROR_CODES.get(type(e), "unexpected")})
        raise


@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    global CTX
    CTX = context
    records = event.get("Records", [])
    # batch lines carry the first record's correlation_id (as Day 6); each record sets its own below
    logger.append_keys(correlation_id=correlation_id(records[0])[0] if records else "m8-empty-batch")
    to_archive = "lambda(refund_decider)->firehose(refund_archive)"
    try:
        archive_batch(firehose, CFG.archive_stream, [archive_line(r, correlation_id(r)[0]) for r in records])
    except ArchiveError as e:
        logger.error("batch.archive_failed", extra={"boundary": to_archive, "record_count": len(records),
                                                    "error_type": type(e).__name__})
        raise                       # nothing decided yet: the whole batch goes back to the queue
    logger.info("batch.archived", extra={"boundary": to_archive, "record_count": len(records)})
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    processor.raise_on_entire_batch_failure = False
    return process_partial_response(event=event, record_handler=record_handler, processor=processor, context=context)
