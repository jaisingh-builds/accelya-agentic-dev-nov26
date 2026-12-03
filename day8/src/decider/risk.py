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
from decide import Decision  # noqa: F401  (apply() returns one)


def should_score(d):
    raise NotImplementedError("Lab 3: see the module docstring")


def features(event, booking, refund_amount, ref):
    raise NotImplementedError("Lab 3: see the module docstring")


def recommend(score, bands):
    raise NotImplementedError("Lab 3: see the module docstring")


def apply(d, recommendation):
    raise NotImplementedError("Lab 3: see the module docstring")
