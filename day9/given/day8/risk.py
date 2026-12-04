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

HOLD = {"manual_review": "R-RISK", "reject_suggested": "R-RISKHIGH", "no_model": "R-NOMODEL"}


def should_score(d):
    return d.decision == "APPROVE"


def _utc(ts):
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def features(event, booking, refund_amount, ref):
    threshold = Decimal(ref.policy["high_value_threshold"][event["currency"]])
    departs = datetime.strptime(booking["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    hours = max(0.0, (departs - _utc(event["cancellation_timestamp"])).total_seconds() / 3600)
    families = ref.rules["fare_families"]
    return {"amount_ratio": round(float(Decimal(refund_amount) / threshold), 4),
            "log_hours": round(math.log1p(hours), 4),
            "family_business": 1 if event["fare_class"] in families["BUSINESS"] else 0,
            "family_saver": 1 if event["fare_class"] in families["SAVER"] else 0}


def recommend(score, bands):
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
        return "no_model"
    s = Decimal(str(score))
    if s < Decimal(bands["manual_review"]):
        return "auto_approve"
    if s < Decimal(bands["reject_suggested"]):
        return "manual_review"
    return "reject_suggested"


def apply(d, recommendation):
    if recommendation == "auto_approve":
        return d
    if recommendation not in HOLD:
        raise ValueError(f"unknown recommendation {recommendation!r}")
    return Decision("MANUAL_REVIEW", HOLD[recommendation], d.refund_amount, "REVIEW")
