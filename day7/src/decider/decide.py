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
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

Decision = namedtuple("Decision", "decision refund_rule_id refund_amount new_state")

ZERO = "0.00"
CENT = Decimal("0.01")
# The ticket's state when a cancellation arrives for a ticket that already has one (step 2). Unchanged by the event.
ALREADY_DECIDED = {
    "REVIEW": ("MANUAL_REVIEW", "R-DUPPENDING"),
    "REFUNDED": ("REJECT", "R-DUPREFUND"),
    "CLOSED": ("REJECT", "R-DECIDED"),
}


def _when(ts):
    """ISO-8601 UTC with a trailing Z -> an aware datetime, so '...:00Z' and '...:00.5Z' compare by time, not by text."""
    return datetime.fromisoformat(ts.replace("Z", "+00:00"))


def _is_stale(event, ticket):
    last_ts = ticket.get("last_event_ts")
    if last_ts is None:
        return False
    return (_when(event["cancellation_timestamp"]), event["event_id"]) < (_when(last_ts), ticket["last_event_id"])


def _family(fare_class, families):
    for name, classes in families.items():
        if fare_class in classes:
            return name
    return None


def decide(event, ticket, booking, ref):
    state = ticket["state"]
    rules = {r["id"]: r for r in ref.rules["rules"]}

    # 1. stale: older than the ticket's last event; the state does not move
    if _is_stale(event, ticket):
        return Decision("REJECT", "R-STALE", ZERO, state)

    # 2. the ticket already has a decision: say so, and leave the state alone
    if state in ALREADY_DECIDED:
        decision, rule_id = ALREADY_DECIDED[state]
        return Decision(decision, rule_id, ZERO, state)

    # 3. the event's fare and currency are a claim; the booking is the truth
    if (Decimal(event["fare_amount"]) != Decimal(booking["fare_amount"])
            or event["currency"] != booking["currency"]):
        return Decision("MANUAL_REVIEW", "R-FAREMISMATCH", ZERO, "REVIEW")

    # 4. Day 2 rules, in the file's order: no-show, departed, then a fare class that belongs to no family
    if event["no_show_flag"]:
        return Decision(rules["R-NOSHOW"]["decision"], "R-NOSHOW", ZERO, "CLOSED")
    if event["departure_status"] == "departed":
        return Decision(rules["R-DEPARTED"]["decision"], "R-DEPARTED", ZERO, "CLOSED")
    family = _family(event["fare_class"], ref.rules["fare_families"])
    if family is None:
        return Decision(rules["R-UNKNOWN"]["decision"], "R-UNKNOWN", ZERO, "REVIEW")

    # 5. the fare family gives a refund percentage, not yet a decision
    rule_id = f"R-{family}"
    refund = (Decimal(booking["fare_amount"]) * rules[rule_id]["refund_pct"] / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    amount = str(refund)
    # the ROUNDED amount is compared with the threshold for its currency; at or above it a person decides
    if refund >= Decimal(ref.policy["high_value_threshold"][event["currency"]]):
        return Decision("MANUAL_REVIEW", "R-HIGHVALUE", amount, "REVIEW")
    return Decision(rules[rule_id]["decision"], rule_id, amount, "REFUNDED")
