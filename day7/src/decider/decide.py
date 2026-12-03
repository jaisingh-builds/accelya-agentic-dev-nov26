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
from decimal import ROUND_HALF_UP, Decimal

Decision = namedtuple("Decision", "decision refund_rule_id refund_amount new_state")

ZERO = "0.00"
CENTS = Decimal("0.01")

# step 2: a ticket that already has a decision keeps it
_ALREADY_DECIDED = {
    "REVIEW": ("MANUAL_REVIEW", "R-DUPPENDING"),
    "REFUNDED": ("REJECT", "R-DUPREFUND"),
    "CLOSED": ("REJECT", "R-DECIDED"),
}


def _is_stale(event, ticket):
    if ticket["last_event_ts"] is None:
        return False
    return (event["cancellation_timestamp"], event["event_id"]) < (ticket["last_event_ts"], ticket["last_event_id"])


def _fare_family(fare_class, ref):
    for family, classes in ref.rules["fare_families"].items():
        if fare_class in classes:
            return family
    return None


def _rule(rule_id, ref):
    return next(r for r in ref.rules["rules"] if r["id"] == rule_id)


def decide(event, ticket, booking, ref):
    state = ticket["state"]

    # 1. stale: older than the ticket's last event, ties broken by event_id
    if _is_stale(event, ticket):
        return Decision("REJECT", "R-STALE", ZERO, state)

    # 2. already decided
    if state in _ALREADY_DECIDED:
        decision, rule_id = _ALREADY_DECIDED[state]
        return Decision(decision, rule_id, ZERO, state)

    # 3. the booking is the truth: the event's fare and currency are only claims
    if (Decimal(event["fare_amount"]) != Decimal(booking["fare_amount"])
            or event["currency"] != booking["currency"]):
        return Decision("MANUAL_REVIEW", "R-FAREMISMATCH", ZERO, "REVIEW")

    # 4. Day 2 rules, first match wins
    if event["no_show_flag"] is True:
        return Decision("REJECT", "R-NOSHOW", ZERO, "CLOSED")
    if event["departure_status"] == "departed":
        return Decision("REJECT", "R-DEPARTED", ZERO, "CLOSED")
    family = _fare_family(booking["fare_class"], ref)
    if family is None:
        return Decision("MANUAL_REVIEW", "R-UNKNOWN", ZERO, "REVIEW")

    # 5. fare family: compute, round, then compare the ROUNDED amount with the threshold
    rule_id = f"R-{family}"
    pct = Decimal(_rule(rule_id, ref)["refund_pct"])
    amount = (Decimal(booking["fare_amount"]) * pct / Decimal(100)).quantize(CENTS, rounding=ROUND_HALF_UP)
    threshold = Decimal(ref.policy["high_value_threshold"][booking["currency"]])
    if amount >= threshold:
        return Decision("MANUAL_REVIEW", "R-HIGHVALUE", str(amount), "REVIEW")
    return Decision("APPROVE", rule_id, str(amount), "REFUNDED")
