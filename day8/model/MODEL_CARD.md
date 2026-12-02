# Model card: refund-risk-v1

| | |
|---|---|
| **What it answers** | How likely is a refund that the rules would APPROVE to be disputed later (chargeback, duplicate claim)? A score from 0 to 1. |
| **Where it runs** | SageMaker Serverless Inference, endpoint `accelya-m8-<id>-refund-risk`, AWS scikit-learn serving image `1.2-1-cpu-py3`, 2048 MB, MaxConcurrency 5 |
| **Who calls it** | The refund decider, step 5e, **only for an APPROVE** below the high-value threshold |
| **Artefact** | `model.json` (coefficients) + `code/inference.py` (handler), packed by `day8/scripts/publish_model.py` into `s3://<bucket>/models/refund-risk/refund-risk-v1/model.tar.gz`. Plain JSON: no pickle, no library version to match. |
| **Type** | Logistic regression, 4 features, trained by `day8/model/train_model.py` (trainer only) |
| **Training data** | **Synthetic.** 20,000 rows drawn from a known formula (seed 8), 16,000 train / 4,000 test. Test AUC 0.844. No real bookings, no real people. |
| **Owner** | Model / rules owner (reference doc H5, H7). A new version needs an H5 review and a decision-diff before it goes live. |

## Inputs: exactly four, all derived, no PII

| Feature | How it is computed (`day8/src/decider/risk.py`) | Range |
|---|---|---|
| `amount_ratio` | refund amount ÷ the high-value threshold for the currency (`ref/policy.json`), 4 dp | 0 to < 1 (≥ 1 is R-HIGHVALUE and is never scored) |
| `log_hours` | ln(1 + hours from `cancellation_timestamp` to 00:00Z on the booking's `journey_date`), hours floored at 0, 4 dp | 0 to ~6.6 |
| `family_business` | 1 if the fare class is in the BUSINESS family | 0 / 1 |
| `family_saver` | 1 if the fare class is in the SAVER family (FLEX is the baseline) | 0 / 1 |

The endpoint **refuses** any other key: `{"features": {...}}` with exactly these four, numbers only. A name, a PNR or the whole event
gets an error, not a score.

## Output, and what the decider does with it

`{"model_version": "refund-risk-v1", "score": 0.183274}`. The bands are **reference data** (`ref/policy.json` → `risk_bands`), so they are pinned
by `ref_data_sha256`, not hidden in the model:

| Score | Recommendation | Decision |
|---|---|---|
| < 0.35 | `auto_approve` | APPROVE (the rule's R-FLEX / R-SAVER / R-BUSINESS) |
| 0.35 to < 0.70 | `manual_review` | MANUAL_REVIEW `R-RISK` |
| ≥ 0.70 | `reject_suggested` | MANUAL_REVIEW `R-RISKHIGH`: **the model never refuses a refund; a reviewer does** |
| no answer in time, an error, or the wrong version | `no_model` | MANUAL_REVIEW `R-NOMODEL` |

Formula: score = 1 / (1 + e^−z), z = −0.770215 + 3.375784·amount_ratio − 0.906532·log_hours + 0.558811·family_business − 0.429973·family_saver.
Large refunds cancelled close to departure score highest.

## Limits

- Synthetic labels: the score is a teaching signal, not a fraud model. Never use it on real data.
- Departure **day** at 00:00Z, not the flight time: the booking reference has no departure time.
- No passenger history (prior refunds, chargebacks): it would need a feature store and a privacy review.
- Every call is logged by `model_version`, recommendation and latency (contract v1.3), and its features, score and class are kept in
  `inference/` in S3: that is the data for H7, the weekly look at reviewer overturns, and for the next version.
