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
ALREADY_DECIDED = {
    "REVIEW": ("MANUAL_REVIEW", "R-DUPPENDING"),
    "REFUNDED": ("REJECT", "R-DUPREFUND"),
    "CLOSED": ("REJECT", "R-DECIDED"),
}


def _is_stale(event, ticket):
    """Older than the ticket's last event. Timestamps are all UTC 'YYYY-MM-DDTHH:MM:SSZ', so they compare as text;
    a tie on the timestamp is broken by event_id."""
    if ticket.get("last_event_ts") is None:
        return False
    return (event["cancellation_timestamp"], event["event_id"]) < (ticket["last_event_ts"], ticket["last_event_id"] or "")


def _rule(ref, rule_id):
    return next(r for r in ref.rules["rules"] if r["id"] == rule_id)


def _fare_family(ref, fare_class):
    return next((fam for fam, classes in ref.rules["fare_families"].items() if fare_class in classes), None)


def decide(event, ticket, booking, ref):
    state = ticket["state"]

    # 1. stale: an older event never changes the ticket
    if _is_stale(event, ticket):
        return Decision("REJECT", "R-STALE", ZERO, state)

    # 2. the ticket already has a decision
    if state in ALREADY_DECIDED:
        decision, rule_id = ALREADY_DECIDED[state]
        return Decision(decision, rule_id, ZERO, state)

    # 3. the event's fare and currency are claims; the booking is the truth
    booking_fare = Decimal(booking["fare_amount"])
    if Decimal(event["fare_amount"]) != booking_fare or event["currency"] != booking["currency"]:
        return Decision("MANUAL_REVIEW", "R-FAREMISMATCH", ZERO, "REVIEW")

    # 4. Day 2 rules, first match wins
    if event["no_show_flag"] is True:
        return Decision(_rule(ref, "R-NOSHOW")["decision"], "R-NOSHOW", ZERO, "CLOSED")
    if event["departure_status"] == "departed":
        return Decision(_rule(ref, "R-DEPARTED")["decision"], "R-DEPARTED", ZERO, "CLOSED")
    family = _fare_family(ref, booking["fare_class"])
    if family is None:
        return Decision(_rule(ref, "R-UNKNOWN")["decision"], "R-UNKNOWN", ZERO, "REVIEW")

    # 5. fare family: compute, round, then compare the ROUNDED amount with the per-currency threshold
    rule = _rule(ref, f"R-{family}")
    refund = (booking_fare * Decimal(rule["refund_pct"]) / Decimal(100)).quantize(CENTS, rounding=ROUND_HALF_UP)
    threshold = Decimal(ref.policy["high_value_threshold"][booking["currency"]])
    if refund >= threshold:
        return Decision("MANUAL_REVIEW", "R-HIGHVALUE", str(refund), "REVIEW")
    return Decision(rule["decision"], rule["id"], str(refund), "REFUNDED")
