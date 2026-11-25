"""Accelya M2 - cancellation refund decision Lambda (SQS-triggered).

Trigger A STANDARD SQS queue -> Lambda event source mapping with ReportBatchItemFailures enabled,
        so only the messageIds in batchItemFailures are redelivered (then DLQ after maxReceiveCount, Day 6).
        Not FIFO-safe: on a FIFO queue we would have to stop at the first failure.

Rules   day2/data/refund_rules.json v1.0, mirrored in FARE_FAMILIES / FAMILY_RULES below. First match wins:
        R-NOSHOW -> R-DEPARTED -> fare family (FLEX / BUSINESS 100 %, SAVER 75 %) -> R-UNKNOWN.
        refund_amount = fare_amount * pct / 100, Decimal, ROUND_HALF_UP, 2 dp, returned as a string.

Six questions, hop SQS -> Lambda:
  1 Push/pull : pull - the Lambda event source mapping polls the queue and invokes with a batch.
  2 Sync/async: the poller waits for the handler (sync invoke), bounded by the function timeout.
  3 Payload   : SQS batch; body = cancellation event JSON (event_id, fare_class, departure_status,
                no_show_flag, fare_amount required; other fields ignored and never logged).
  4 Role      : function role needs sqs:ReceiveMessage, sqs:DeleteMessage, sqs:GetQueueAttributes on
                the one queue ARN, plus log writes on its own log group. This code calls no AWS API.
  5 Failure   : invalid record -> ERROR cancellation.invalid + batchItemFailures (only it is redelivered);
                anything unexpected -> exception -> whole batch retried.
  6 Corr. ID  : messageAttributes.correlation_id; minted (m2-<uuid>) if absent or malformed, then the
                same id is used on every line for that record, always together with message_id.

Logs    docs/LOGGING_CONTRACT.md v1.1. Never the body, passenger_name, contact_email or fare_amount.
Check   python3 day2/tests/run_and_check.py
"""
import json
import re
import sys
import uuid
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

SERVICE = "accelya-m2-cancellation"
BOUNDARY = "sqs->lambda"

FARE_FAMILIES = {
    "FLEX": {"Y", "B", "M"},
    "SAVER": {"K", "L", "Q", "V"},
    "BUSINESS": {"J", "C", "D"},
}
FAMILY_RULES = {          # family -> (refund_rule_id, decision, refund_pct)
    "FLEX": ("R-FLEX", "APPROVE", 100),
    "BUSINESS": ("R-BUSINESS", "APPROVE", 100),
    "SAVER": ("R-SAVER", "APPROVE", 75),
}
REQUIRED_FIELDS = ("event_id", "fare_class", "departure_status", "no_show_flag", "fare_amount")
CENT = Decimal("0.01")

_CORRELATION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_EVENT_ID = re.compile(r"^[A-Za-z0-9-]{1,40}$")
_FARE_CLASS = re.compile(r"^[A-Z]$")
_AIRLINE_CODE = re.compile(r"^[A-Z0-9]{2}$")


class InvalidCancellation(ValueError):
    """The record can never be processed as sent; error_code says why (never the field's value)."""

    def __init__(self, error_code):
        super().__init__(error_code)
        self.error_code = error_code


def emit(level, message, correlation_id, **fields):
    """One contract-shaped JSON line. Keys with no value are left out (the contract forbids nulls)."""
    line = {
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "level": level,
        "service": SERVICE,
        "correlation_id": correlation_id,
        "boundary": BOUNDARY,
        "message": message,
    }
    line.update({k: v for k, v in fields.items() if v is not None})
    sys.stdout.write(json.dumps(line) + "\n")


def correlation_id_for(record):
    """The record's correlation_id attribute, or a newly minted one. Returns (id, minted)."""
    cid = record.get("messageAttributes", {}).get("correlation_id", {}).get("stringValue")
    if isinstance(cid, str) and _CORRELATION_ID.match(cid):
        return cid, False
    return f"m2-{uuid.uuid4().hex}", True


def parse_cancellation(body):
    """Parse and validate the SQS body. Raises InvalidCancellation; never returns partial data."""
    try:
        cancellation = json.loads(body)
    except (TypeError, json.JSONDecodeError):
        raise InvalidCancellation("invalid_json") from None
    if not isinstance(cancellation, dict):
        raise InvalidCancellation("invalid_json")
    if any(field not in cancellation for field in REQUIRED_FIELDS):
        raise InvalidCancellation("missing_field")
    if not isinstance(cancellation["event_id"], str) or not _EVENT_ID.match(cancellation["event_id"]):
        raise InvalidCancellation("invalid_event_id")
    if not isinstance(cancellation["fare_class"], str) or not _FARE_CLASS.match(cancellation["fare_class"]):
        raise InvalidCancellation("invalid_fare_class")
    if not isinstance(cancellation["no_show_flag"], bool):
        raise InvalidCancellation("invalid_no_show_flag")
    if not isinstance(cancellation["departure_status"], str):
        raise InvalidCancellation("invalid_departure_status")
    if not isinstance(cancellation["fare_amount"], str):
        raise InvalidCancellation("invalid_fare_amount")      # money arrives as a string, never a float
    try:
        fare_amount = Decimal(cancellation["fare_amount"])
    except InvalidOperation:
        raise InvalidCancellation("invalid_fare_amount") from None
    if not fare_amount.is_finite() or fare_amount < 0:
        raise InvalidCancellation("invalid_fare_amount")
    cancellation["fare_amount"] = fare_amount
    return cancellation


def decide_refund(fare_class, departure_status, no_show_flag, fare_amount):
    """Apply refund_rules.json v1.0, first match wins. Returns (refund_rule_id, decision, refund_amount)."""
    if no_show_flag:
        rule_id, decision, pct = "R-NOSHOW", "REJECT", 0
    elif departure_status == "departed":
        rule_id, decision, pct = "R-DEPARTED", "REJECT", 0
    else:
        family = next((name for name, classes in FARE_FAMILIES.items() if fare_class in classes), None)
        rule_id, decision, pct = FAMILY_RULES.get(family, ("R-UNKNOWN", "MANUAL_REVIEW", 0))
    refund_amount = (fare_amount * pct / Decimal(100)).quantize(CENT, rounding=ROUND_HALF_UP)
    return rule_id, decision, refund_amount


def handler(event, context):
    batch_cid = context.aws_request_id
    records = event.get("Records", [])
    emit("INFO", "batch.received", batch_cid, record_count=len(records))

    failures, decisions = [], []
    for record in records:
        message_id = record["messageId"]
        cid, minted = correlation_id_for(record)
        if minted:
            emit("WARNING", "correlation_id.minted", cid, message_id=message_id)
        try:
            cancellation = parse_cancellation(record.get("body"))
        except InvalidCancellation as e:
            emit("ERROR", "cancellation.invalid", cid, message_id=message_id,
                 error_type="InvalidCancellation", error_code=e.error_code)
            failures.append({"itemIdentifier": message_id})
            continue

        rule_id, decision, refund_amount = decide_refund(
            cancellation["fare_class"], cancellation["departure_status"],
            cancellation["no_show_flag"], cancellation["fare_amount"])
        airline_code = cancellation.get("airline_code")
        emit("WARNING" if decision == "MANUAL_REVIEW" else "INFO", "cancellation.decided", cid,
             message_id=message_id, event_id=cancellation["event_id"],
             airline_code=airline_code if isinstance(airline_code, str) and _AIRLINE_CODE.match(airline_code) else None,
             fare_class=cancellation["fare_class"], refund_rule_id=rule_id, decision=decision)
        decisions.append({"event_id": cancellation["event_id"], "decision": decision,
                          "refund_rule_id": rule_id, "refund_amount": str(refund_amount)})

    emit("WARNING" if failures else "INFO", "batch.completed", batch_cid, record_count=len(decisions))
    return {"batchItemFailures": failures, "decisions": decisions}
