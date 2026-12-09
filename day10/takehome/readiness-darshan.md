# Take-home readiness check · baggage-delay compensation pipeline (proposal v0.9)

Reviewer: `darshan`  ·  Design reviewed: `day10/takehome/ARCHITECTURE.md`  ·  Checklist: `day10/reviews/m10-readiness-review.template.md`

**Verdict: not ready.** The pipeline pays money automatically, yet it can pay the same passenger more than once, pay for
a bag that has already arrived, pay the wrong amount, and loop on a bad message forever, and nobody would be told.

## 1. Findings (12 rows of the checklist)

| # | Area | Finding | The design line it rests on | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | **MISSING** | "Testing: \"tested manually with five scans in dev\"." · "Rules (the 24 h threshold, 10 %, the cap) are constants in the code." | No golden cases, no edge cases (exactly 24 h, cap boundary, missing fare, currency without decimals), no determinism test. Rules as code constants means a rule change is a code deploy with no rule version recorded on a payment, so a payment can't be explained or replayed later |
| 2 | Idempotency | **MISSING** | "the baggage system resends on timeout" · "SQS standard queue" · "writes … to the `payments` table with `PutItem`, calls the payment provider (`POST /pay`)" | Three independent sources of duplicates: the producer's resend, SQS standard's at-least-once delivery, and the whole-batch retry (row 7). `PutItem` has no condition, so a duplicate silently overwrites, and `POST /pay` is called again with no idempotency key: **every duplicate is a second payment** |
| 3 | Ordering | **MISSING** | "Scans can arrive out of order" · "SQS standard queue: bag-events" · "If the scan status is `DELAYED_24H` it [pays]" | A standard queue has no ordering, and the decision looks at ONE scan, not the bag's state. A late `DELAYED_24H` scan processed after the bag's `DELIVERED` scan still pays. Fix: a FIFO queue grouped by bag tag, so each bag's scans are processed in order (the same pattern as our refund pipeline, grouped by PNR) |
| 4 | Money | **MISSING** | "compensation = `fare * 0.1` (Python `float`), capped at 100 in the booking currency" | `float` gives binary rounding errors (e.g. `0.1 * 3` is 0.30000000000000004); no rounding rule. "100 in the booking currency" is 100 USD but also 100 JPY or 100 INR: the cap means a different value per currency. No check that the amount ≤ fare, no currency on the record |
| 5 | Reconciliation | **MISSING** | "A nightly job lists the payments table and emails finance a CSV." | A list of what we wrote is not a reconciliation. Nothing matches scans received ↔ decisions ↔ provider payments by ID, so a lost scan, a double payment or a provider failure is invisible. A full table scan nightly also grows without bound |
| 6 | Traceability | **MISSING** | "logs `print(f\"paid {pnr} {passenger_name} {amount}\")`" · diagram: no correlation id anywhere | No correlation_id from `/scan` through the queue to the payment; free-text `print` lines can't be queried reliably. From the logs you can't answer "why was this bag paid twice?" |
| 7 | Failure paths | **MISSING** | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)." · "reads the booking from the PSS API (p99 4 s, no timeout configured)" · "batch size 10, timeout 60 s" | A poison scan fails its whole batch forever (no maxReceiveCount, no DLQ), re-running the 9 good scans each time, and **re-paying** any that already paid (row 2). PSS with no timeout: 10 × p99 4 s = 40 s before the payment calls, so a slow PSS times the Lambda out mid-batch, after some payments were already made. No partial batch response, no classification of retryable vs. data errors |
| 8 | Observability | **MISSING** | "No alarms yet (\"we will watch the dashboard\")." | Nobody watches a dashboard at 3 a.m. No alarm on queue age / depth, errors, payment-provider failures or payment volume, and no runbook. The first sign of a duplicate-payment loop would be finance's statement |
| 9 | Security | **MISSING** | "both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" · "writes `{scan_id, pnr, passenger_name, email, amount}`" · the `print` line · "API key auth" | Full access to every table and queue in the account, shared by both functions. PII (name, email) in the payments table and in the logs, which are kept forever (row 10). An API key identifies a caller, it does not authenticate one: anyone with the key can POST a `DELAYED_24H` scan and trigger a payment |
| 10 | Cost | **MISSING** | "Logs: retention \"never expire\"." · "Cost: \"Lambda is cheap\"." | Logs (with PII) grow forever. The real cost driver is not Lambda but the failure modes: an infinite retry loop re-invokes the batch, re-calls PSS (per-call cost and rate limits) and re-pays real money. No cost per bag, no budget alarm |
| 11 | HITL | **MISSING** | "pay the passenger an interim compensation automatically" · Flow step 2 | Every case is paid with no human path: no review for high amounts, a missing fare, a PSS lookup failure or a suspicious pattern (many delays for one PNR). Failures have no disposition and no owner (no DLQ, no inbox) |
| 12 | AI use / change control | **MISSING** | "Deployment: console, one account for dev and prod." | No record of how the design or code was produced or reviewed (no prompts, no review). Console deployment in a shared dev/prod account: a dev test with "five scans" can pay real passengers, and there is no repeatable, reviewed deployment |

12 of 12 rows have a specific finding: 12 MISSING, 0 RISK, 0 OK.

## 2. The three changes I would require before production

1. **Make the payment exactly-once per bag-delay, end to end.**
   *Scenario:* the baggage system times out on `POST /scan` for bag `AI123456` and resends it; SQS standard also
   delivers the original twice. Three `compensate` invocations each call `POST /pay`: the passenger is paid 3 × 100.
   Finance finds it at month end when the provider statement doesn't match. *Change:* a business key
   (`bag_tag + delay_event`), a conditional write (`attribute_not_exists`) that records the decision BEFORE paying, the
   provider called with that key as its idempotency key, and the stored decision re-used on any retry (never
   recomputed). Reconciliation by that key, not by a nightly list.
2. **Bounded, classified failure handling.**
   *Scenario:* one scan has a malformed fare. Its batch fails, SQS redelivers the same 10 scans every visibility
   timeout for the whole retention period; each retry re-calls PSS and re-pays the scans that succeeded before the
   failure. Meanwhile PSS slows to 8 s and the 60 s Lambda times out mid-batch. Nobody notices: there are no alarms.
   *Change:* `ReportBatchItemFailures` (partial batch), `maxReceiveCount` + a DLQ with an alarm on DLQ depth, explicit
   timeouts (connect 1 s, read 2 s) and a retry budget for PSS and the provider, data errors decided (a review case)
   rather than retried, and alarms on queue age, errors and payment volume with a runbook line each.
3. **Correct money and no PII where it doesn't belong.**
   *Scenario:* a JPY booking: the cap of "100" pays ¥100 (about 70 US cents) while a USD booking pays $100; a float
   fare times 0.1 is rounded differently in the payments table and in finance's CSV. The `print` line puts the
   passenger's name next to the amount in logs kept forever, readable by everyone with log access. *Change:* `Decimal`
   with ROUND_HALF_UP, a per-currency cap from versioned reference data (rules version on every payment), currency on the
   record, an amount ≤ fare check; structured JSON logs with identifiers only (no name, no email), a retention period,
   PII only where the payment needs it, and least-privilege roles, one per function.

## 3. One diagram correction: ingest → queue → compensate

The hop I would change is `L1 → SQS standard → L2`: it is where duplicates, ordering and the infinite retry are born.
No ingest Lambda (API Gateway's direct SQS integration validates and forwards), a FIFO queue grouped by bag tag with
content dedup on `scan_id`, a DLQ, and a compensate step that records the decision before it pays.

```mermaid
flowchart LR
  BRS["Baggage system (bag scans)"] -->|"POST /scan (IAM SigV4, JSON schema)"| API["API Gateway"]
  API -->|"SendMessage: MessageGroupId = bag_tag, MessageDeduplicationId = scan_id, correlation_id"| Q["SQS FIFO: bag-events.fifo"]
  Q -->|"maxReceiveCount 5"| DLQ["SQS FIFO DLQ: bag-events-dlq.fifo (alarm: depth > 0)"]
  Q -->|"batch, ReportBatchItemFailures"| L2["Lambda: compensate"]
  L2 -->|"GetItem / conditional TransactWrite (bag state + decision, before paying)"| T[("DynamoDB: bag-state + payments (no PII)")]
  L2 -->|"POST /pay, Idempotency-Key = bag_tag + delay_event, 1 s / 2 s timeouts"| PAY["Payment provider API"]
  L2 -->|"JSON logs: identifiers only"| LOGS["CloudWatch Logs (retention 30 d)"]
```

## 4. AI use

Drafted with an AI assistant (Devin) at my request, as part of the Day 10 session. The prompt, verbatim:

> "Take-home (individual, due within 48 hours): `day10/takehome/README.md`. Apply the checklist to an architecture you
> haven't seen (`day10/takehome/ARCHITECTURE.md`) and push `day10/takehome/readiness-<id>.md`."

with `day10/takehome/README.md`, `day10/takehome/ARCHITECTURE.md` and the checklist template as context.

**What I changed, and what I checked and kept:**

- **Changed: row 10 (Cost), RISK → MISSING.** The draft marked it RISK because the design does mention cost.
  I don't accept that: "Lambda is cheap" is an opinion, not a cost analysis. There is no cost per bag, no budget and
  no alarm, so there is nothing to assess. That makes it MISSING, like the other eleven rows.
- **Changed: row 3 (Ordering), one fix instead of two.** The draft offered "per-bag state and a stale check, or a FIFO
  queue". I chose the FIFO queue grouped by bag tag and removed the alternative, because it's the pattern we built and
  tested in the refund pipeline (FIFO grouped by PNR), so it's the one I can defend from my own evidence.
- **Kept, after checking: row 12 read as change control.** The baggage design has no AI component, so "AI use" can't be
  scored literally. I agree with reading it as the closest real gap: no record of how the design was reviewed, console
  deployments, and one account for dev and prod.
- **Kept, after checking: the order of the three required changes.** Exactly-once payment stays first, because
  a duplicate payment is real money leaving the business and the design has three separate ways to cause one (the
  producer's resend, SQS standard, the whole-batch retry). Failure handling is second because it is what turns one bad
  scan into repeated payments.
