# Readiness review: baggage-delay compensation pipeline v0.9 (rohitb)

Reviewer: rohitb. Reviewed: `day10/takehome/ARCHITECTURE.md` (another team's proposal, not seen before).
Checklist: `day10/reviews/m10-readiness-review.template.md`, rows 1-12. Written from the document only: I did not run
anything. Where a row asks for evidence that only exists once something is built, I say what the document would have to show.

**Verdict: not ready.** The design pays real money automatically, and it can pay the same bag twice, pay after the
bag was delivered, and lose or repeat a whole batch with nobody alerted.

## 1. Findings

| # | Area | Finding | Line it rests on | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | **RISK** | "tested manually with five scans in dev" | Five hand-made scans cannot show ordering, resends or provider failure. No expected-decision file, no determinism test, no statement of what is real and what is simulated. |
| 2 | Idempotency | **MISSING** | "the baggage system resends on timeout" and "writes `{scan_id, ...}` to the `payments` table with `PutItem`" | SQS standard delivers at least once and the sender resends, so the same scan arrives twice. `PutItem` has no condition, so the second one overwrites the first, and `POST /pay` has no idempotency key: the passenger is paid twice and the table shows one payment. |
| 3 | Ordering | **MISSING** | "Scans can arrive out of order" and "SQS standard queue: bag-events" | Standard queues have no per-bag order and the design has no bag state. A late `DELAYED_24H` scan processed after `DELIVERED` pays a passenger whose bag arrived. Nothing like an R-STALE check exists. |
| 4 | Money | **MISSING** | "`fare * 0.1` (Python `float`), capped at 100" | Float on money, no rounding rule, and no currency handling beyond "in the booking currency". `0.1` is not exact in binary, so amounts can differ by a cent between runs. The payment record is also written before the provider call, so a provider failure leaves a "payment" that was never paid. |
| 5 | Reconciliation | **MISSING** | "A nightly job lists the payments table and emails finance a CSV" | It lists what was written, not what was received. A scan that was dropped, dead-lettered (there is no DLQ) or failed after `PutItem` is invisible. Nothing compares scans in, payments out and provider confirmations, and nothing is matched by scan ID. |
| 6 | Traceability | **MISSING** | "The **ingest** Lambda adds `received_at` and forwards" | Only a timestamp is added. There is no correlation ID from the API through the queue to the payment, so "why was passenger X paid?" cannot be answered from CloudWatch alone. |
| 7 | Failure paths | **MISSING** | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)" and "no timeout configured" | One poison scan blocks and repeats 9 healthy ones forever. Scans already paid in the batch are paid again on each retry. The PSS call has a p99 of 4 s and no timeout, so 10 calls can exceed the 60 s function limit. |
| 8 | Observability | **MISSING** | "No alarms yet ("we will watch the dashboard")" and "retention 'never expire'" | Nobody is paged when payments fail or the queue grows. Retention never expires, and the logs hold names (row 9). |
| 9 | Security | **MISSING** | "both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" and "logs `print(f"paid {pnr} {passenger_name} {amount}")`" | Full-access managed policies on a role that also calls a payment API. The ingest function can read the payments table. Passenger name and e-mail are stored in the table and the name is written to the logs. |
| 10 | Cost | **RISK** | "Lambda is cheap" | No estimate, and the real costs are not Lambda: payment provider fees per call and never-expiring logs. A retry loop with no DLQ multiplies both. |
| 11 | HITL | **MISSING** | "paid ... automatically" (Goal) and the flow in section 2 | There is no review path. A high amount, an unknown booking or a currency mismatch is paid or fails like any other. Finance sees a CSV the next morning, after the money has moved. |
| 12 | AI use | **MISSING** | (nothing in the document) | The proposal says nothing about whether an assistant wrote it or its code, and keeps no prompts. The checklist cannot be scored on this row: the document should state it. |

Deployment ("console, one account for dev and prod", rules as constants in the code) supports rows 1 and 9: a
threshold change is a code change, and there is no safe place to test a payment.

## 2. The three changes I would require before production

1. **Pay once, in order.** Replace the standard queue with FIFO (group = bag or PNR, dedup = scan ID). Before calling the
   provider, write a conditional record keyed by scan ID (only if it does not exist) in the same step as the bag's
   state, and send the provider an idempotency key derived from the scan ID. Compute with `Decimal`, round half up.
   *Failure it prevents:* the baggage system times out and resends a `DELAYED_24H` scan, the first copy is still in
   flight, and the passenger is paid twice. Or the delivered scan overtakes the delayed one and a passenger whose
   bag arrived is paid. The passenger is happy, finance finds out at the month-end audit.
2. **Fail one scan, not the batch.** Set `maxReceiveCount` (5) with a DLQ and an alarm on its depth, use partial
   batch responses, give the PSS and payment calls explicit timeouts, and write the payment record only after the
   provider answers (with a status column). *Failure it prevents:* one malformed scan, or a slow PSS, makes all 10
   scans in the batch retry forever; the 9 healthy ones are paid again every time, and nobody is told.
3. **See it and limit it.** One role per function with named actions on named tables, no names or e-mails in
   logs or in the table, log retention set (30 days), alarms on errors, DLQ depth and payment-provider failures with a
   runbook line each, and a correlation ID from `/scan` to the payment. *Failure it prevents:* a provider outage
   fails every payment for a night. Nobody notices until finance asks why the CSV is empty, and one leaked
   function role can delete the whole payments table.

## 3. One diagram correction: the compensate hop

The hop I would change is `L2 -> PAY` (and the queue in front of it). It pays directly from a standard queue with no
guard. Corrected:

```mermaid
flowchart LR
  Q["SQS FIFO: bag-events (group = PNR, dedup = scan_id) + DLQ"] --> L2["Lambda: compensate (timeouts, partial batch)"]
  L2 -->|"conditional put: scan_id new, bag state not DELIVERED"| T[("DynamoDB: payments + bag state")]
  T -->|"only if new"| L2
  L2 -->|"POST /pay with Idempotency-Key = scan_id"| PAY["Payment provider API"]
  L2 -->|"amount over limit or booking unknown"| REV["SNS: review inbox (human decides)"]
  Q -. "5 failed receives" .-> DLQ["DLQ + alarm"]
```

## 4. AI use

I used an AI assistant (Claude) to read the document with me and to draft this file; I checked each finding against the
quoted line myself.

**The prompt I gave:** I asked Claude to "review the baggage pipeline proposal with the 12 row readiness checklist, for every row quote the exact line from the document and say PRESENT, RISK or MISSING, dont make up evidence".

**One finding I rejected:** For row 12 (AI use), the assistant first wanted to put "not applicable", because it thought this row is about how the proposal was written and not about the pipeline. I did not agree. The checklist is asking if the document say whether an assistant was used, and this proposal say nothing about it, so nobody can score the row. If I put "not applicable" the gap is hidden. So I kept MISSING.
