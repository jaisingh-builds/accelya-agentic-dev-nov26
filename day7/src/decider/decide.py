"""Step 5e: decide. Lab 2: write this with your assistant (day7/prompts/m7-prompts.md, Part A).

A PURE function: same inputs, same decision, every time. No clock, no AWS, no randomness, no logging.

decide(event, ticket, booking, ref) -> Decision(decision, refund_rule_id, refund_amount, new_state)
  event    the validated cancellation event (dict; fare_amount is a string like "8450.00")
  ticket   {"state": NONE|REVIEW|REFUNDED|CLOSED, "version": int, "last_event_ts": str|None, "last_event_id": str|None}
  booking  the booking record for event["ticket_number"] (ref/bookings.json): fare_amount, currency, fare_class, ...
  ref      ref_data.RefData: .rules (ref/refund_rules.json, Day 2) and .policy (ref/policy.json)

Order (docs/REFERENCE_ARCHITECTURE.md §4 and §5, first match wins):
  1. R-STALE        REJECT, state unchanged: the event is older than the ticket's last event
                    (compare (cancellation_timestamp, event_id) with (last_event_ts, last_event_id))
  2. already decided, state unchanged:
                    REVIEW -> MANUAL_REVIEW R-DUPPENDING;  REFUNDED -> REJECT R-DUPREFUND;  CLOSED -> REJECT R-DECIDED
  3. R-FAREMISMATCH MANUAL_REVIEW -> REVIEW: event fare or currency differs from the booking (the booking is the truth)
  4. Day 2 rules    R-NOSHOW, R-DEPARTED -> REJECT, CLOSED;  fare class in no family -> MANUAL_REVIEW R-UNKNOWN, REVIEW
  5. fare family    (FLEX, BUSINESS, SAVER) is NOT yet a decision. In this order:
                    a. refund_amount = booking fare * refund_pct / 100
                    b. round to 2 dp, ROUND_HALF_UP
                    c. compare the ROUNDED amount with ref.policy["high_value_threshold"][currency]
                    d. >= threshold -> MANUAL_REVIEW R-HIGHVALUE, REVIEW (refund_amount kept: the reviewer sees it)
                       <  threshold -> APPROVE R-FLEX / R-BUSINESS / R-SAVER, REFUNDED
  REFUNDED means "refund approved and recorded". Paying it is downstream (SNS -> payments in production; not in this lab).

Money: Decimal only, refund_amount = fare * refund_pct / 100, ROUND_HALF_UP to 2 dp, returned as a string.
Every refund_amount that isn't a computed refund is "0.00".
"""
from collections import namedtuple
from decimal import Decimal, ROUND_HALF_UP

Decision = namedtuple("Decision", "decision refund_rule_id refund_amount new_state")

_ZERO = "0.00"
_TWO = Decimal("0.01")


def _fmt(amount):
    return str(amount.quantize(_TWO, rounding=ROUND_HALF_UP))


def decide(event, ticket, booking, ref):
    # 1. R-STALE: event is older than the ticket's last event
    last_ts = ticket.get("last_event_ts")
    last_id = ticket.get("last_event_id")
    if last_ts is not None and last_id is not None:
        event_key = (event["cancellation_timestamp"], event["event_id"])
        ticket_key = (last_ts, last_id)
        if event_key <= ticket_key:
            return Decision("REJECT", "R-STALE", _ZERO, ticket["state"])

    # 2. Already decided by ticket state
    state = ticket["state"]
    if state == "REVIEW":
        return Decision("MANUAL_REVIEW", "R-DUPPENDING", _ZERO, "REVIEW")
    if state == "REFUNDED":
        return Decision("REJECT", "R-DUPREFUND", _ZERO, "REFUNDED")
    if state == "CLOSED":
        return Decision("REJECT", "R-DECIDED", _ZERO, "CLOSED")

    # 3. R-FAREMISMATCH: event fare or currency differs from booking (booking is truth)
    if (event["fare_amount"] != booking["fare_amount"]
            or event["currency"] != booking["currency"]):
        return Decision("MANUAL_REVIEW", "R-FAREMISMATCH", _ZERO, "REVIEW")

    # 4. Day 2 rules: R-NOSHOW, R-DEPARTED
    if event.get("no_show_flag") is True:
        return Decision("REJECT", "R-NOSHOW", _ZERO, "CLOSED")
    if event.get("departure_status") == "departed":
        return Decision("REJECT", "R-DEPARTED", _ZERO, "CLOSED")

    # 5. Fare family rules
    fare_class = booking["fare_class"]
    currency = booking["currency"]
    fare_amount = Decimal(booking["fare_amount"])
    fare_families = ref.rules["fare_families"]

    rule_id = None
    refund_pct = None
    for family, classes in fare_families.items():
        if fare_class in classes:
            rule_id = f"R-{family}"
            for rule in ref.rules["rules"]:
                if rule["id"] == rule_id:
                    refund_pct = Decimal(rule["refund_pct"])
                    break
            break

    if rule_id is None:
        # R-UNKNOWN: fare class in no family
        return Decision("MANUAL_REVIEW", "R-UNKNOWN", _ZERO, "REVIEW")

    # 5a-5b: compute and round the refund amount
    refund_amount = (fare_amount * refund_pct / Decimal("100")).quantize(
        _TWO, rounding=ROUND_HALF_UP
    )

    # 5c-5d: compare with high_value_threshold
    threshold_str = ref.policy["high_value_threshold"].get(currency)
    if threshold_str is not None and refund_amount >= Decimal(threshold_str):
        return Decision("MANUAL_REVIEW", "R-HIGHVALUE", _fmt(refund_amount), "REVIEW")

    return Decision("APPROVE", rule_id, _fmt(refund_amount), "REFUNDED")
