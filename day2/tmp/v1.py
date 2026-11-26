"""Technical prompt v1 - ticket cancellation refund Lambda.

Usage: paste TECHNICAL_PROMPT into the coding assistant, or
    python3 day2/tmp/v1.py            # prints the prompt
"""

TECHNICAL_PROMPT = """\
## Business requirement (one line, from the business)
When an agency cancels an air ticket, decide the refund from the ORIGINAL issued ticket and its
ORIGINAL fare, and record the decision so settlement can pay or reject it.

## Technical prompt

**Role:** You are a senior Python 3.12 engineer on Accelya's airline settlement platform (AWS, us-east-1,
AWS SAM). Follow AGENTS.md exactly: airline vocabulary only, resource prefix `accelya-m2-<learner>-`,
docs/LOGGING_CONTRACT.md, no speculative abstraction (plain functions).

**Task:** Write ONE Lambda, `accelya-m2-<learner>-refund-decider`, that processes a ticket cancellation
and returns a refund decision.

**Input (cancellation request, JSON):**
- `ticket_number` (13 digits, string), `pnr` (6 chars), `airline_code` (2 chars),
  `agency_iata` (8 digits), `cancellation_date` (YYYY-MM-DD), `correlation_id` (optional).
- Validate every field; reject unknown fields.

**Original ticket lookup:**
- Read the original issued ticket by `ticket_number` from DynamoDB table
  `accelya-m2-<learner>-issued-tickets` (key: `ticket_number`).
- Fields used: `pnr`, `airline_code`, `agency_iata`, `fare_class`, `od_pair`, `issue_date`,
  `departure_date`, `fare_amount`, `tax_amount`, `currency`, `coupon_status` (OPEN / USED / REFUNDED).
- The cancellation's `pnr`, `airline_code` and `agency_iata` must match the original ticket.

**Refund rules (illustrative - confirm with the business before coding):**
| fare_class group | Before departure                          | After departure / any coupon USED |
|------------------|-------------------------------------------|-----------------------------------|
| F, J (flexible)  | fare_amount + tax_amount, no penalty       | taxes only                        |
| Y, B, M          | fare_amount - 10% penalty + tax_amount     | taxes only                        |
| Q, V, other promo| non-refundable fare; tax_amount only       | taxes only                        |
- Never refund more than the original `fare_amount + tax_amount`.
- Already REFUNDED -> decision `REJECTED`, reason `already_refunded`.

**Money:** `decimal.Decimal` only, parsed from strings, quantized to 2 places with `ROUND_HALF_UP`.
Never float. Currency of the refund = currency of the original ticket.

**Output (decision record):**
`ticket_number`, `pnr`, `airline_code`, `decision` (APPROVED / PARTIAL / REJECTED), `reason_code`,
`refund_fare_amount`, `refund_tax_amount`, `refund_total`, `penalty_amount`, `currency`,
`settlement_date`, `correlation_id`.
Write it to `accelya-m2-<learner>-refund-decisions` (key: `ticket_number`) with a conditional put
(`attribute_not_exists(ticket_number)`) so a repeated cancellation is idempotent and returns the
stored decision. Then mark the original ticket's `coupon_status` REFUNDED.

**Must:**
- Answer the six service-boundary questions (docs/service-boundary-6q.md) for every hop:
  caller -> Lambda, Lambda -> issued-tickets table, Lambda -> refund-decisions table.
- IAM: `dynamodb:GetItem` on the issued-tickets table ARN, `dynamodb:PutItem` on the refund-decisions
  table ARN, `dynamodb:UpdateItem` on the issued-tickets table ARN, log writes on its own log group only.
  No `*` actions or resources.
- Config (table names) from environment variables; no account ids, keys or secrets in code.
- Logging per docs/LOGGING_CONTRACT.md: one JSON object per line with `ts`, `level`, `service`,
  `correlation_id`, `boundary`, `message`; only keys in docs/logging-contract.json.
  Log identifiers and counts and the decision code only.
- Explicit error paths, each logged at ERROR with `boundary` and `error_type`:
  invalid input (not retried), ticket not found, PNR/agency mismatch, DynamoDB ClientError (re-raised).

**Must not:** log `fare_amount`, refund amounts, PNR lists, passenger names or raw exception messages;
use float for money; use generic names (`order`, `user`, `item`, `transaction_amount`).

**Constraints:** serverless only; memory <= 512 MB; timeout 10 s; sandbox max 10 Lambdas for the course.

**Output wanted:**
1. `src/refund_decider/app.py` (handler + plain functions).
2. SAM resources for the function and both tables in `template.yaml`.
3. Unit tests with botocore Stubber, no AWS account needed, covering: each fare_class group before
   and after departure, already refunded, ticket not found, PNR mismatch, repeated cancellation
   (idempotent), rounding at .005, and that no log line contains a fare amount or PNR.
4. The six-question table for each hop.
"""

if __name__ == "__main__":
    print(TECHNICAL_PROMPT)
