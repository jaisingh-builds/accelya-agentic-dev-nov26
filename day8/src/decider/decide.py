"""Step 5e: decide. A PURE function: same inputs, same decision, every time. No clock, no AWS, no randomness.

decide(event, ticket, booking, ref) -> Decision(decision, refund_rule_id, refund_amount, new_state)

Order (reference doc §4 and §5, first match wins):
  1. R-STALE        the event is older than the ticket's last event (cancellation_timestamp, ties by event_id)
  2. ticket already decided: REVIEW -> R-DUPPENDING, REFUNDED -> R-DUPREFUND, CLOSED -> R-DECIDED
  3. R-FAREMISMATCH the event's fare or currency differs from the booking record (the booking is the truth)
  4. Day 2 rules    R-NOSHOW, R-DEPARTED, else R-UNKNOWN for a class in no family
  5. fare family    compute, round HALF_UP, compare with the threshold: R-HIGHVALUE (review) or APPROVE
"""
from collections import namedtuple
from decimal import ROUND_HALF_UP, Decimal

Decision = namedtuple("Decision", "decision refund_rule_id refund_amount new_state")
ZERO = "0.00"


def _money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def is_stale(event, ticket):
    if not ticket.get("last_event_ts"):
        return False
    return (event["cancellation_timestamp"], event["event_id"]) < (ticket["last_event_ts"], ticket["last_event_id"])


def _family(fare_class, rules):
    for family, classes in rules["fare_families"].items():
        if fare_class in classes:
            return family
    return None


def decide(event, ticket, booking, ref):
    state = ticket.get("state", "NONE")
    if is_stale(event, ticket):
        return Decision("REJECT", "R-STALE", ZERO, state)
    if state == "REVIEW":
        return Decision("MANUAL_REVIEW", "R-DUPPENDING", ZERO, state)
    if state == "REFUNDED":
        return Decision("REJECT", "R-DUPREFUND", ZERO, state)
    if state == "CLOSED":
        return Decision("REJECT", "R-DECIDED", ZERO, state)

    if event["currency"] != booking["currency"] or _money(event["fare_amount"]) != _money(booking["fare_amount"]):
        return Decision("MANUAL_REVIEW", "R-FAREMISMATCH", ZERO, "REVIEW")

    rules = ref.rules
    if event["no_show_flag"] is True:
        return Decision("REJECT", "R-NOSHOW", ZERO, "CLOSED")
    if event["departure_status"] == "departed":
        return Decision("REJECT", "R-DEPARTED", ZERO, "CLOSED")
    family = _family(event["fare_class"], rules)
    if family is None:
        return Decision("MANUAL_REVIEW", "R-UNKNOWN", ZERO, "REVIEW")
    rule = next(r for r in rules["rules"] if r["id"] == f"R-{family}")
    # the booking's fare, not the event's: they are equal here, but the truth is the booking
    amount = (_money(booking["fare_amount"]) * Decimal(rule["refund_pct"]) / Decimal(100)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)
    threshold = ref.policy["high_value_threshold"].get(event["currency"])
    if threshold is not None and amount >= Decimal(threshold):
        return Decision("MANUAL_REVIEW", "R-HIGHVALUE", str(amount), "REVIEW")
    return Decision("APPROVE", rule["id"], str(amount), "REFUNDED")
