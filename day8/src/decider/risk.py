"""Step 5e, Module 8: the refund-risk model's inputs, and how its answer becomes a decision. PURE: no AWS, no clock,
no logging. Same inputs, same outputs, every time. The model itself runs on SageMaker (scorer.py calls it).

should_score(d) -> bool
  True only when decide() said APPROVE. Every other decision is final without the model: no cost, no latency,
  no cold start. R-HIGHVALUE never reaches the model (it is already MANUAL_REVIEW).

features(event, booking, refund_amount, ref) -> dict with exactly these four keys (day8/model/MODEL_CARD.md):
  amount_ratio     float(Decimal(refund_amount) / Decimal(ref.policy["high_value_threshold"][event["currency"]])),
                   rounded to 4 places
  log_hours        hours = (booking["journey_date"] at 00:00:00Z) - event["cancellation_timestamp"], in hours,
                   floored at 0; log_hours = round(math.log1p(hours), 4)
  family_business  1 if event["fare_class"] is in ref.rules["fare_families"]["BUSINESS"], else 0   (int)
  family_saver     1 if event["fare_class"] is in ref.rules["fare_families"]["SAVER"], else 0      (int)
  Nothing else: no PNR, no ticket, no names, no amounts. Features go to S3 (inference/) and to the endpoint, never
  to the logs.

recommend(score, bands) -> str        bands = ref.policy["risk_bands"], thresholds as strings
  First: a score that is not a finite number in [0, 1] (negative, > 1, NaN, infinite) -> "no_model". Never put a
  broken score into a band: a negative one would otherwise land in auto_approve.
  Then compare Decimal(str(score)) with Decimal(bands[...]):
  score < bands["manual_review"]        -> "auto_approve"
  score < bands["reject_suggested"]     -> "manual_review"
  otherwise                             -> "reject_suggested"

apply(d, recommendation) -> Decision   (d is decide()'s APPROVE)
  "auto_approve"      -> d unchanged
  "manual_review"     -> MANUAL_REVIEW, R-RISK,     same refund_amount, new_state REVIEW
  "reject_suggested"  -> MANUAL_REVIEW, R-RISKHIGH, same refund_amount, new_state REVIEW
  "no_model"          -> MANUAL_REVIEW, R-NOMODEL,  same refund_amount, new_state REVIEW
  anything else       -> ValueError
  The model can hold a refund for a human. It can never refuse one: only a reviewer rejects (H1).
"""
import math
from datetime import datetime, timezone
from decimal import Decimal

from decide import Decision

RECOMMENDATIONS = {
    "manual_review": "R-RISK",
    "reject_suggested": "R-RISKHIGH",
    "no_model": "R-NOMODEL",
}


def should_score(d):
    return d.decision == "APPROVE"


def _utc(ts):
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def features(event, booking, refund_amount, ref):
    threshold = Decimal(ref.policy["high_value_threshold"][event["currency"]])
    ratio = Decimal(refund_amount) / threshold
    journey = datetime.fromisoformat(booking["journey_date"]).replace(tzinfo=timezone.utc)
    hours = max((journey - _utc(event["cancellation_timestamp"])).total_seconds() / 3600, 0.0)
    families = ref.rules["fare_families"]
    fare_class = event.get("fare_class")
    return {
        "amount_ratio": round(float(ratio), 4),
        "log_hours": round(math.log1p(hours), 4),
        "family_business": int(fare_class in families.get("BUSINESS", [])),
        "family_saver": int(fare_class in families.get("SAVER", [])),
    }


def recommend(score, bands):
    if isinstance(score, bool) or not isinstance(score, (int, float)):
        return "no_model"
    if not math.isfinite(score) or score < 0 or score > 1:
        return "no_model"
    value = Decimal(str(score))
    if value < Decimal(bands["manual_review"]):
        return "auto_approve"
    if value < Decimal(bands["reject_suggested"]):
        return "manual_review"
    return "reject_suggested"


def apply(d, recommendation):
    if recommendation == "auto_approve":
        return d
    if recommendation not in RECOMMENDATIONS:
        raise ValueError(f"unknown recommendation: {recommendation!r}")
    return Decision("MANUAL_REVIEW", RECOMMENDATIONS[recommendation], d.refund_amount, "REVIEW")
