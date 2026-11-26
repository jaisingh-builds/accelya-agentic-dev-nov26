# Critical review of `m2-arch-options-v1.md`

Reviewer stance: assume this goes live for real refunds next month. What breaks, what is missing, what is wrong?

**What holds up:**
- SQS FIFO grouped by pnr for the decision path
- DynamoDB for lookups, with reporting moved off it (no table scans)
- Least-privilege IAM
- Decimal money handling
- An alarm on the DLQ
- Canary deploys

The gaps below are ranked by impact.

---

## Severity 1 - money or ordering can go wrong

### 1.1 Double refunds: idempotency is per event, not per ticket
- **Gap:** the conditional put and FIFO dedup are keyed on `event_id`. If the agent and the passenger both cancel the same `ticket_number` (two events with different `event_id`), or the producer re-sends with a new id, both are APPROVED and both refunds are paid.
- **Also missing:** no check against the ticket's state (already refunded, exchanged, partly flown). FIFO dedup only lasts 5 minutes.
- **Fix:** one `TransactWriteItems` with two writes: the decision item, plus a `TICKET#<ticket_number>` item with condition `attribute_not_exists OR status <> REFUNDED`. A losing duplicate becomes `REJECT, R-DUPLICATE`.
- **Also fix:** a `ConditionalCheckFailed` on the same `event_id` must count as **success** (already processed), not as a batch item failure. The v1 doc does not say this, so a naive build would send duplicates to the DLQ.

### 1.2 The per-pnr ordering guarantee breaks once a message goes to the DLQ
- **Gap:** after `maxReceiveCount = 3` the failed message moves to the DLQ and its **message group unblocks**. The next message for that pnr (for example the rebooking) is processed even though its cancellation never was, which is exactly what the requirement forbids.
- **Also:** redriving later puts the old cancellation *behind* newer events for the same pnr.
- **Fix (choose one):**
  - (a) **Park the pnr.** When a record fails for good, write `PNR#<pnr> status=BLOCKED`. Every later message for that pnr goes to a holding queue until an operator clears it, then all of them are redriven in order.
  - (b) No DLQ for retryable errors. Keep retrying with a high `maxReceiveCount` and alert on `ApproximateAgeOfOldestMessage`. Send only *malformed* bodies to the DLQ, since there is nothing to reorder for those.
- **Write it down:** which failures are "poison" and which are "retry".

### 1.3 Nothing happens after a decision
- **Gap:** the flow stops at a DynamoDB row. Nobody consumes it:
  - no payment instruction or settlement posting
  - no passenger or agent notification
  - no hand-off to BSP/ARC refund processing
- **Missing for MANUAL_REVIEW:** no work queue, owner, SLA or UI, and no path to record the reviewer's final decision.
- **Fix:**
  - Publish `refund.decided.v1` to an EventBridge bus (take this part of Option B) so payments and notifications can subscribe.
  - Give MANUAL_REVIEW a work list: GSI `status = MANUAL_REVIEW`, plus an alarm on items older than the SLA.
  - Give reviewers a resolve API that updates the item with who resolved it and why.

### 1.4 The reporting lake misses updates and counts duplicates
- **Gap 1, dropped updates:** the Pipe filter passes only `INSERT`. When a MANUAL_REVIEW is resolved (a `MODIFY`), the lake never sees it, so reports show a final status that is wrong.
- **Gap 2, duplicates:** Streams -> Pipe -> Firehose is at-least-once, so the lake gets **duplicate rows** and Athena totals are **overstated**. For a settlement report that is a financial error.
- **Fix:**
  - Pass `INSERT` and `MODIFY`, and treat the lake as an **event log**.
  - Report from a view that keeps the latest row per `event_id` (`ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY decided_at DESC) = 1`).
  - Optionally run a nightly compaction that removes duplicates (Athena CTAS or an Iceberg table with `MERGE`).

### 1.5 `settlement_date` is undefined and partitioned by the wrong clock
- **Gap 1, wrong clock:** the Firehose prefix `settlement_date=!{timestamp:yyyy-MM-dd}` is **when Firehose received the record**, not the business settlement date. Records near midnight, records retried for hours, and records redriven from the DLQ land in the wrong day's partition.
- **Gap 2, no definition:** no document says what `settlement_date` is (cancellation date? BSP period? decision date?) or who sets it.
- **Gap 3, incomplete reports:** the 01:00 report runs with no completeness check. Records still in the Firehose buffer or being retried are silently left out.
- **Fix:**
  - Define `settlement_date` with the settlement team. Set it in the Lambda.
  - Use Firehose **dynamic partitioning** on the record field (`!{partitionKeyFromQuery:settlement_date}`, about +$0.05/month).
  - Run the report at a cut-off (for example 03:00). First compare the DynamoDB GSI count for the date with the Athena distinct `event_id` count. If they differ, mark the report "incomplete" and alert.

---

## Severity 2 - failures that would go unnoticed

### 2.1 Some DLQs have no alarm
- **Gap:** `pipe-dlq`, `scheduler-dlq` and Firehose's `errors/` prefix have no alarm, but section 2 relies on them. The Scheduler hop mentions an "Athena alarm" that is not in the alarm list.
- **Risk:** stream records expire after **24 h**, so a Pipe failure that nobody sees over a weekend is permanent data loss in the lake.
- **Fix:**
  - An alarm on every DLQ (about 9 alarms, ~$0.90/month).
  - An EventBridge rule on `Athena Query State Change = FAILED` -> SNS.
  - An S3 event on `errors/` -> SNS.
  - A composite "reporting pipeline unhealthy" alarm.

### 2.2 No SLO, so the alarm thresholds are guesses
- **Gap:** "Age > 900 s" and "ERROR > 10 in 5 min" have no basis. A single malformed record will not trip the ERROR alarm (the DLQ alarm catches it only after 3 attempts × the visibility timeout ≈ 9+ minutes).
- **Also missing:** no dashboard, no named owner or on-call rota, and no runbook steps beyond "redrive".
- **Fix:**
  - Set an SLO, for example "99% of cancellations decided within 5 minutes; 100% of decisions in the lake by 03:00 for the previous day". Derive the alarms from it.
  - Build one CloudWatch dashboard.
  - Write runbooks per alarm: what it means, how to diagnose (log query by `message_id`), how to redrive.

### 2.3 Peak load is assumed, not tested
- **Gap:** "50/min" is the stated peak. But the design's own disruption rule (`R-AIRLINE-DISRUPTION`, from the handler prompt) applies when a flight is cancelled, which produces **hundreds of cancellations in seconds** (a full widebody is 300+).
- **Not checked:** FIFO limits per message group, ESM maximum concurrency 10, and DynamoDB on-demand scaling from a cold, quiet table. No load test is planned.
- **Fix:**
  - Agree the real disruption peak, for example 2,000 in 10 minutes.
  - Enable FIFO high-throughput mode.
  - Pre-warm DynamoDB (warm throughput) or accept a short burst of throttling.
  - Load-test with synthetic fixtures before go-live.

---

## Severity 3 - security, compliance, data management

### 3.1 PII still sits in the queues
- **Gap:** the doc says PII never reaches DynamoDB or the lake. But `passenger_name` and `contact_email` sit in the SQS body for up to **4 days** (the default retention), and up to **14 days** in the DLQ. Anyone with `sqs:ReceiveMessage` can read them, and the DLQ redrive runbook gives operators that access.
- **Fix:**
  - Data minimisation: ask the producer to drop fields the decision does not need. If the name and email are only for notifications, send a reference instead.
  - Otherwise restrict DLQ access to a break-glass role, and set DLQ retention to the minimum the runbook needs.

### 3.2 Encryption and audit trail may not satisfy finance auditors
- **Gap:** AWS-owned or managed keys were chosen to save $1/month. But refund data is financial: auditors usually want key-level access control and key usage in CloudTrail (customer-managed KMS), plus CloudTrail data events on the lake.
- **Fix:** confirm the audit requirement. Budget for 1 customer-managed key per environment (~$1 + requests) and CloudTrail S3 data events for the lake bucket only.

### 3.3 Who sees what in the lake, and for how long
- **Gap 1, access:** the settlement team is probably in **another AWS account**, and the doc does not say how it gets access.
- **Gap 2, column permissions:** no column-level control on `refund_amount` / `pnr`.
- **Gap 3, retention:** no retention policy. Financial records often need about 7–10 years, while query results and logs need far less. The DynamoDB table grows forever with no TTL or archive.
- **Fix:**
  - Lake Formation, or a cross-account bucket policy plus a Glue Catalog resource policy.
  - S3 lifecycle: lake moves to Glacier Instant Retrieval after 1 year and is deleted at the retention limit.
  - DynamoDB TTL after N months (the lake keeps the history).

### 3.4 The payload contract is a promise with no check
- **Gap:** "fields may be added, never removed" is not enforced. There is no `schema_version` in the event and no validation against a schema.
- **Fix:**
  - Add `schema_version` to the event.
  - Validate against a JSON Schema in the handler.
  - Add a contract test with the producer in CI.

---

## Severity 4 - design and operations

### 4.1 Rules can only change through a code deploy
- **Gap:** `refund_rules.json` is bundled with the Lambda, so every rule change (like the 70% no-show change) is a code deploy. `rules_version` is mentioned but not designed.
- **Missing:** no effective dates. A new policy usually applies to tickets *issued* after a date, not to every cancellation from deploy time onward.
- **Fix:** AWS AppConfig (validator + gradual rollout + rollback, ~$0 at this volume). Rules carry `effective_from`, and the decision stores `rules_version`.

### 4.2 No disaster recovery targets
- **Gap:** single region. PITR covers bad writes, not a regional outage. No RPO/RTO is stated, so nobody can say whether that is acceptable.
- **Fix:** state the RPO/RTO. The minimum is AWS Backup with a cross-region copy of the table and a tested IaC redeploy. Global tables only if RTO is in minutes.

### 4.3 The cost estimate is optimistic
- **Prices are unverified:** all prices are from memory. The Pipe's stream-read cost (~$0.52) rests on a guessed polling rate, and it is the second-biggest line.
- **Only one environment is costed:** dev, test and prod is ~3x the fixed costs (alarms, polling, metrics), so still under ~$10/month.
- **Missing lines:** dynamic partitioning, extra alarms (2.1), customer-managed KMS, CloudTrail data events, AWS Backup, and AppConfig together add roughly **$3–6/month**.
- **People cost is ignored:** people-time on alerts and manual reviews will cost far more than AWS. The doc should say so.
- **Fix:** re-price in the AWS Pricing Calculator for 3 environments with the added items, and record the assumptions next to the numbers.

### 4.4 The Firehose question is left open, and the sandbox may block it
- **Gap:** the "No Kinesis" non-goal question was raised but not answered. The course sandbox may also block Firehose, Pipes, Glue or Lake Formation.
- **Fix:** before building, run a quick check that each service can be created in the sandbox. Keep the fallback ready: DynamoDB incremental export to S3, then Athena.

### 4.5 Small inconsistencies in v1
- The text says 6 alarms. The doc's own hops need ~9 (see 2.1).
- The Scheduler hop's "a failed query raises an Athena alarm" has no matching alarm.
- "Partition projection, no crawler" and "dynamic partitioning on settlement_date" must use the same `projection.settlement_date.format`. The doc doesn't specify it.
- `PENDING_REVIEW`, FIFO vs standard and Firehose are still open (v1 §6). They should block the build, not sit in a footnote.

---

## Gap scorecard

| Area | v1 status | After fixes |
|---|---|---|
| Correctness (no double refund, ordering) | **Weak** (1.1, 1.2) | Ticket-level guard + park the pnr |
| End-to-end business flow | **Incomplete** (1.3) | Event bus + MANUAL_REVIEW workflow |
| Reporting accuracy | **Weak** (1.4, 1.5) | Updates + dedup view + business-date partitions + completeness check |
| Detecting failures | Partial (2.1, 2.2) | Alarm on every DLQ + SLO + runbooks |
| Scale | Untested (2.3) | Agreed peak + load test |
| Security / compliance | Partial (3.1–3.4) | PII minimised, audit trail, lake access, retention |
| Change and DR | Missing (4.1, 4.2) | AppConfig rules + RPO/RTO |
| Cost | Optimistic (4.3) | Calculator, 3 environments, ~$10–15/month all-in |

**Bottom line:** v1 is a sound *pipeline*, but not yet a sound *refund system*. Before calling it production-ready, fix:
1. Idempotency per ticket.
2. Ordering after a failure.
3. What happens after a decision.
4. Accurate reports.

None of these changes the service choices much, and the cost stays in the tens of dollars a month.
