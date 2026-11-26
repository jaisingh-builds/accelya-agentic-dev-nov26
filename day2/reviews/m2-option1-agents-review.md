# Option 1 - Review against AGENTS.md

**Subject:** Option 1 (SQS -> Lambda -> DynamoDB -> EventBridge -> SNS)
**Source:** `day2/outputs/m2-arch-variants-akhil.md`, lines 40-59
**Reviewed against:** `AGENTS.md` (coding rules, platform, domain, review)
**Reviewer:** Akhil | **Date:** 2026-11-24

Severity: BLOCKER = must fix before merge, MAJOR = fix before build, MINOR = cleanup.

---

## D1 - Generic, unscoped IAM roles  [BLOCKER]
- **Line(s):** 49, 50, 51, 52, 53 (IAM Role column: "Lambda exec role", "EventBridge role", "SNS role")
- **AGENTS.md rule:** "IAM: named actions on ARN-scoped resources. Never `\"Action\": \"*\"` or `\"Resource\": \"*\"`."
- **Failure mode:** One shared, unscoped role across every hop is over-privileged. A compromised or buggy Lambda can touch any resource in the account; blast radius is unbounded and the design cannot pass least-privilege review.
- **Fix:** Give each function its own role with named actions on specific ARNs:
  - SQS->Lambda: `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on the queue ARN only.
  - Lambda->DynamoDB: `dynamodb:PutItem` (+ `ConditionExpression`) on the table ARN only.
  - Lambda->EventBridge: `events:PutEvents` on the specific bus ARN only.
  - EventBridge->SNS: `sns:Publish` on the topic ARN only.

## D2 - No resource names (naming convention)  [BLOCKER]
- **Line(s):** 45, 49-53 (every resource is unnamed: "DynamoDB (PNR State)", "SQS", "SNS", ...)
- **AGENTS.md rule:** "Every resource name starts `accelya-m<module>-<learner>-`."
- **Failure mode:** Resources are unidentifiable and will collide across learners in the shared sandbox; ARN-scoped IAM (D1) is impossible without concrete names; governance/ownership cannot be enforced.
- **Fix:** Name every resource, e.g. `accelya-m2-akhil-cancellations` (queue), `accelya-m2-akhil-cancellations-dlq`, `accelya-m2-akhil-decisions` (table), `accelya-m2-akhil-decisions-topic`, function `accelya-m2-akhil-cancellation`.

## D3 - Fare amount and PNR leave the trust boundary  [BLOCKER]
- **Line(s):** 53 (SNS -> Settlement Team payload = "Email/SMS + JSON"); propagated by 50, 51, 52 (`{pnr, decision, amount, ...}` / `{detail: {pnr, ...}}`)
- **AGENTS.md rule:** "Never log file contents, full payloads, PNR lists or fare amounts - log identifiers and counts only." (reinforced by the prompt non-goal, output line 26)
- **Failure mode:** Regulated settlement data (`fare_amount`, `pnr`) is pushed to external email/SMS channels - an unauditable disclosure of sensitive financial/PII data; privacy and compliance breach.
- **Fix:** Notifications and emitted events carry identifiers + decision only (`event_id`, `decision`, `refund_rule_id`). Never place `fare_amount`, `pnr`, or `ticket_number` on an SNS/email/SMS payload. Keep money inside the trust boundary (DynamoDB, encrypted) and let the settlement team read it there.

## D4 - Logging contract not applied  [MAJOR]
- **Line(s):** 42, 45 (no logging described); Correlation ID column (49-53) names `event_id` but no structured log line is specified
- **AGENTS.md rule:** "Every log line is ONE JSON object with `level`, `service`, `correlation_id`, `message`."
- **Failure mode:** Logs will not conform to `docs/logging-contract.json` (fails `check_logs.py`); no consistent `service`/`correlation_id`; a single cancellation cannot be traced across the 5 hops.
- **Fix:** Specify structured JSON logging on every hop: `service = "accelya-m2-cancellation"`, `correlation_id` on every line, log the SQS `message_id` per record, and `message`/`level`. Never log body/PII/fare (ties to D3).

## D5 - Error paths are vague, not explicit  [MAJOR]
- **Line(s):** 49 ("DLQ after 3 retries"), 50 ("Lambda retry, then DLQ"), 52 ("SNS DLQ"), 53 ("Manual escalation")
- **AGENTS.md rule:** "Every error path is explicit: catch the specific exception, log it at ERROR with the boundary name."
- **Failure mode:** No named exceptions, no boundary-tagged ERROR logs, and no SQS partial-batch handling. A single bad record re-raises and retries/loses the whole batch; failures are silent.
- **Fix:** Per boundary, catch the specific exception and log ERROR with the boundary name + `error_type` + `correlation_id`. Use SQS `ReportBatchItemFailures` and return `batchItemFailures` for only the failed records; define `maxReceiveCount` and a CloudWatch alarm on DLQ depth.

## D6 - Generic field name "amount"  [MINOR]
- **Line(s):** 50 (`{pnr, decision, amount, timestamp}`)
- **AGENTS.md rule:** "Never use generic names: `order`, `user_id`, `item`, `transaction_amount`." Use airline vocabulary.
- **Failure mode:** `amount` is ambiguous and drifts from the glossary (`fare_amount` input, `refund_amount` output), causing review friction and mapping errors.
- **Fix:** Rename to `refund_amount` (output) and keep `fare_amount` for input, per `glossary/airline.md`.

## D7 - Summary contradicts the hop table  [MINOR]
- **Line(s):** 42 ("Synchronous Lambda processing") vs 49 (SQS -> Lambda marked Pull / Async)
- **AGENTS.md rule:** Service-boundary discipline ("Answer the six service-boundary questions for every hop") - answers must be internally consistent.
- **Failure mode:** The one-line summary misdescribes the trigger as synchronous; reviewers get a wrong mental model of backpressure/retry behaviour.
- **Fix:** Correct the summary to "asynchronous, SQS-polled (pull) batch processing".

---

## Summary

| ID | Defect | Line(s) | Severity |
|----|--------|---------|----------|
| D1 | Unscoped IAM roles | 49-53 | BLOCKER |
| D2 | No resource names | 45, 49-53 | BLOCKER |
| D3 | fare_amount/PNR leave trust boundary | 53 (50-52) | BLOCKER |
| D4 | Logging contract not applied | 42, 45, 49-53 | MAJOR |
| D5 | Vague error paths | 49, 50, 52, 53 | MAJOR |
| D6 | Generic field name "amount" | 50 | MINOR |
| D7 | Summary vs table inconsistency | 42 vs 49 | MINOR |

**Verdict:** Architecture choice is sound, but NOT mergeable as specified - 3 BLOCKERs (D1, D2, D3) must be fixed first. D3 (fare/PNR to email/SMS) is the highest-risk item.

**Note (outside AGENTS.md, from the handler spec):** deterministic money math (`Decimal`, `ROUND_HALF_UP`, 2dp, string), first-match-wins rule order, and conditional-write idempotency are enforced by `day2/tests/run_and_check.py` when you build the handler.
