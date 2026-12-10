# Take-home readiness check · baggage-delay compensation pipeline (proposal v0.9)

Reviewer: `vikramsing`  ·  Reviewed: `day10/takehome/ARCHITECTURE.md`  ·  Branch: `day10-vikramsing`

Verdict: **NOT READY.** The happy path is simple, but the design pays money from an at-least-once, unordered queue with no
idempotency, no dead-letter queue, a float amount and no alarms. Every row of the checklist has a finding.

## 1. Findings table

| # | Area | Finding | The design says (quoted) | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | **MISSING** | "tested manually with five scans in dev" | No golden cases, no test for the 24 h threshold, the 10 % rate, the cap, or a duplicate scan. Rules are "constants in the code", so no decision can say which rule version produced it. |
| 2 | Idempotency | **MISSING** | "the baggage system resends on timeout" · "`PutItem`" · "calls the payment provider (`POST /pay`)" | A resend (or an SQS redelivery) runs the whole step again. `PutItem` has no condition, and `/pay` carries no idempotency key, so the passenger is paid twice. |
| 3 | Ordering | **MISSING** | "Scans can arrive out of order" · "SQS standard queue" | A standard queue gives no order and the design has no stale-event check. A late `DELAYED_24H` scan arriving after the bag was delivered still pays. `received_at` is the arrival time, not the scan time, so it cannot order events. |
| 4 | Money | **MISSING** | "compensation = `fare * 0.1` (Python `float`), capped at 100" | Float arithmetic has no defined rounding to the cent, and the cap is applied after the multiplication with no currency handling. It must be `Decimal`, `ROUND_HALF_UP`, a string in the record. |
| 5 | Reconciliation | **MISSING** | "A nightly job lists the payments table and emails finance a CSV" | The table is written before the payment call, so a row does not prove a payment. Nothing matches scan IDs to provider payments, and an email CSV is not a control. |
| 6 | Traceability | **MISSING** | "logs `print(f"paid {pnr} {passenger_name} {amount}")`" | No correlation id on any hop, free-text logs, and the only key is `scan_id` in the table. One bag cannot be followed from the POST to the payment. |
| 7 | Failure paths | **MISSING** | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)" · "no timeout configured" | One bad scan is retried forever and holds back 9 good ones. The PSS call has no timeout, so a slow PSS exhausts the 60 s Lambda timeout and the whole batch is retried, calling `/pay` again for scans that already paid. |
| 8 | Observability | **MISSING** | "No alarms yet ("we will watch the dashboard")" · "retention 'never expire'" | Nobody is paged when the queue backs up or payments fail. No threshold, no runbook line. |
| 9 | Security | **MISSING** | "one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" · `{… passenger_name, email …}` | Managed full-access policies on one shared role: either Lambda can delete every table and queue. Name and email are stored in `payments` and printed in the log. |
| 10 | Cost | **RISK** | "Lambda is cheap" · "retention 'never expire'" | No estimate. Retries without a DLQ multiply invocations and provider calls. Logs that never expire grow without bound, and one account for dev and prod hides the real cost. |
| 11 | HITL | **MISSING** | (nothing in the proposal) | No human path when the PSS read fails, the provider rejects the payment, the booking is not found or the amount is disputed. Money moves with no reviewer channel and no list of open cases. |
| 12 | AI use | **MISSING** | (the proposal does not mention it) | No prompts or rejected outputs are recorded. Whether the 10 % / 24 h / cap rules came from an assistant or a policy owner is not known. |

## 2. The three changes I would require before production

**1. Make payment idempotent and ordered (rows 2, 3).**
Use an SQS **FIFO** queue with `MessageGroupId` = booking/bag and the scan id as the deduplication id. Before calling
`/pay`, write a `PENDING` row with a **conditional put** (`attribute_not_exists(scan_id)`), send the scan id as the provider's
idempotency key, and mark `PAID` afterwards. Order by the scan's own time and reject a stale event.
*Scenario:* the baggage system times out and resends the `DELAYED_24H` scan, and SQS redelivers it as well. Today the
passenger is paid three times and finance notices at month end. With the conditional put and the key, the second and third
runs are `duplicate_skipped`. A late DELAYED scan after DELIVERED is refused as stale instead of paying.

**2. Failure handling you can see (rows 7, 8).**
Return a **partial batch response**, set `maxReceiveCount` to 3 with a **DLQ**, set a timeout on the PSS client (2 s) and
size the Lambda timeout above batch size × worst case. Log one structured line per outcome with a correlation id, raise
alarms on DLQ depth, queue age and payment errors, and write a runbook line for each.
*Scenario:* the PSS slows to its 4 s p99. Ten scans take 40 s plus the payment calls, the 60 s timeout fires, the whole batch
retries and calls `/pay` again for the scans that already succeeded. Support finds out from a passenger. With the changes,
only the failed scan is retried, it lands on the DLQ after three tries, and the on-call engineer is paged.

**3. Money, privacy and least privilege (rows 4, 9).**
Compute the amount with `Decimal` and `ROUND_HALF_UP`, as a string. Move the 24 h threshold, the 10 % rate and the cap into
versioned reference data, and pin its hash in every payment record. Drop `passenger_name` and `email` from the table and the
log. Give each Lambda its own role with the actions it needs on the resources it uses, and separate dev and prod accounts.
*Scenario:* a fare of 1,234.55 × 0.1 in float is not exactly 123.455, so rounding differs between runs and across thousands of
bags the books do not balance. A support engineer searching the logs for a PNR sees the passenger's name, and a bug in
`ingest` can delete the `payments` table because both functions share `AmazonDynamoDBFullAccess`.

## 3. One diagram correction: the `compensate` hop

Today `Q --> L2 --> PAY` with the payment written before the call and no way to know the outcome. I would change that hop.

```mermaid
flowchart LR
  Q["SQS FIFO: bag-events<br/>group = booking, dedup = scan_id"] --> L2["Lambda: compensate<br/>partial batch response"]
  L2 -->|"conditional put PENDING<br/>(attribute_not_exists scan_id)"| T[("DynamoDB: payments")]
  L2 -->|"POST /pay<br/>Idempotency-Key = scan_id"| PAY["Payment provider API"]
  PAY -->|"result"| L2
  L2 -->|"mark PAID / FAILED"| T
  Q -. "3 failed receives" .-> DLQ["DLQ + alarm + runbook"]
  L2 -->|"MANUAL_REVIEW<br/>(PSS down, provider rejects)"| REV["Reviewer inbox (SNS / SQS)"]
```

## 4. AI use

I used an assistant (Claude Code) to draft this review from `ARCHITECTURE.md` and the 12-row checklist. The prompt was:
"Apply the course review checklist (`day10/reviews/m10-readiness-review.template.md`, rows 1-12) to
`day10/takehome/ARCHITECTURE.md`: findings per row with the quoted line, the three changes I would require with a concrete
failure scenario, and one Mermaid correction. Keep it short."

Findings and suggestions from the draft that I **rejected**:
- *Move the compensation flow to Step Functions.* Rejected: an asynchronous start does not preserve per-booking order, and the
  state-transition cost is higher than a single Lambda for a flow this short. A FIFO queue with a conditional put solves the
  actual problem (duplicates and order).
- *Customer-managed KMS keys for the table and queue.* Rejected as out of scope for the three required changes. It is a
  reasonable later hardening, but it does not prevent any failure above.
- Row 10 was first scored "MISSING"; I changed it to **RISK**, because the proposal does say something about cost ("Lambda is
  cheap"), it just has no number.
