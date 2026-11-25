## Business requirement (one line, from the business)
When an agency cancels a ticket, the platform must decide the refund amount automatically and record the decision for settlement.

## Technical prompt

**Role:** You are a senior Python engineer on Accelya's airline settlement platform on AWS (region us-east-1, Python 3.12, AWS SAM).

**Task:** Write ONE Lambda function `accelya-m2-<learner>-refund-decider` plus its SAM template snippet and unit tests.

**Input:** A cancellation request as JSON (one per invocation), fields:
`pnr`, `ticket_number`, `airline_code`, `fare_class`, `od_pair`, `issue_date`, `departure_date`,
`cancellation_date`, `fare_amount`, `taxes_amount`, `currency`, `agency_iata`, `correlation_id` (optional).

**Refund rules (rules as data, not hard-coded if/else):**
- Cancelled >= 24 h before `departure_date`: refund `fare_amount` minus the fare-class penalty.
- Cancelled between 1 days between and 1 week before `departure_date`: refund `fare_amount` minus 50% of the fare-class penalty.
- Cancelled < 24 h before `departure_date`: taxes only (non-refundable fare).  
- Cancelled within 24 h of `issue_date` : full refund, no penalty.
- Taxes (`taxes_amount`) are always refundable.
- Refund is never negative and never more than `fare_amount + taxes_amount`.

**Output:** A refund decision JSON:
`ticket_number`, `airline_code`, `decision` (FULL_REFUND | PARTIAL_REFUND | TAXES_ONLY | REJECTED),
`refund_amount`, `penalty_amount`, `currency`, `rule_id` applied, `decided_at`, `correlation_id`.
Write it to `s3://accelya-m2-<learner>-<acct>/decisions/<settlement_date>/<ticket_number>.json`.

**Must:**
- Use `Decimal` for all money; round half-up to 2 decimal places in the ticket's `currency`.
- Be idempotent: the same `ticket_number` cancelled twice yields one decision (skip if the decision object already exists).
- Validate input: missing field, bad date, `cancellation_date` before `issue_date`, or unknown `fare_class` -> REJECTED with a reason code, never an exception to the caller.
- One JSON log line per event with `level`, `service`, `correlation_id`, `message`; mint a correlation_id if none is supplied.

**Must not:**
- Never log `fare_amount`, `refund_amount`, PNRs or full payloads - log `ticket_number` hash, `decision`, `rule_id` and counts only.
- No `"Action": "*"` or `"Resource": "*"`; no secrets or account ids in code; no servers.

**Constraints:** 1 Lambda (sandbox max 10 for the course), memory 256 MB, timeout 10 s.
IAM: `s3:GetObject` on the rules config key, `s3:PutObject` + `s3:GetObject` on `decisions/*` only, logs on its own log group.

**Output wanted:**
1. `src/refund_decider/app.py` (handler + pure `decide_refund()` function, no AWS calls inside it).
2. `src/refund_decider/rules.json` (sample fare-class rules).
3. SAM resources: function, role, log group (7-day retention).
4. `tests/test_refund_decider.py` covering: full refund in 24 h window, partial with penalty, taxes-only no-show, non-refundable fare class, duplicate cancellation, invalid input, currency rounding.
5. The six service-boundary answers for the hop that invokes this Lambda and for Lambda -> S3.