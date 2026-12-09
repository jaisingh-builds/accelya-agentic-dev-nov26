# Take-home readiness check · Baggage-delay compensation pipeline (proposal v0.9)

Participant: `amol`  ·  Checklist: `day10/reviews/m10-readiness-review.template.md`, rows 1-12  ·  Design: `day10/takehome/ARCHITECTURE.md`

**Verdict: not ready.** It pays money automatically, but resends can pay twice, a person is never in the loop, and
passenger names go into the logs.

## 1. Findings

| # | Area | Finding | The design says | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | **MISSING** | "tested manually with five scans in dev" | No automated tests for the pay rule (24 h, 10 %, cap), so a change to a constant ships unchecked. |
| 2 | Idempotency | **MISSING** | "the baggage system resends on timeout" · "writes … to the `payments` table with `PutItem`" · "calls the payment provider (`POST /pay`)" | A resent scan becomes a second message, a second `PutItem` (overwrite, no condition) and a second `/pay`. Nothing keys the payment on the bag. |
| 3 | Ordering | **RISK** | "SQS standard queue" · "Scans can arrive out of order" | A late `DELAYED_24H` scan processed after the bag's `DELIVERED` scan still pays. Nothing compares scan time with the bag's last state. |
| 4 | Money | **RISK** | "compensation = `fare * 0.1` (Python `float`)" | Float money gives cents that don't reconcile with finance's CSV. The cap is "100 in the booking currency", which means 100 INR and 100 USD are treated the same. |
| 5 | Reconciliation | **MISSING** | "A nightly job lists the payments table and emails finance a CSV" | Nothing matches what was paid by the provider against what the table says, so a `/pay` that succeeded after a timeout is invisible. |
| 6 | Traceability | **MISSING** | `print(f"paid {pnr} {passenger_name} {amount}")` | No correlation id from `/scan` to `/pay`. A plain print can't be queried as JSON. |
| 7 | Failure paths | **MISSING** | "On any exception the whole batch fails … maxReceiveCount not set, no DLQ" · "PSS API (p99 4 s, no timeout configured)" | One bad scan retries the whole batch of 10 for ever, and the other 9 (already paid) pay again. A slow PSS call uses up the 60 s timeout. |
| 8 | Observability | **MISSING** | "No alarms yet ('we will watch the dashboard')" | Nobody watches a dashboard at 3 a.m. Failed or doubled payments are found by the passenger first. |
| 9 | Security | **RISK** | "one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" · `{… passenger_name, email, amount}` · log line with `passenger_name` | Both Lambdas can delete any table or queue in the account. Name and email are stored and logged when only `pnr` is needed. |
| 10 | Cost | **RISK** | "retention 'never expire'" · "Lambda is cheap" | Logs grow for ever, and they hold PII. The endless retry loop (row 7) is what makes Lambda expensive. |
| 11 | HITL | **MISSING** | "pay the passenger an interim compensation automatically" | Every payment is automatic. There is no review for high amounts, a missing booking, or a bag claimed twice. |
| 12 | AI use / change control | **RISK** | "Deployment: console, one account for dev and prod. Rules … are constants in the code" | Changing 10 % to 15 % means a console edit in production, with no review and no record of which rule paid which passenger. |

## 2. The three changes I'd require before production

1. **Pay once per bag (idempotency key + conditional write before `/pay`).**
   *Scenario:* the baggage system times out on bag `BAG123` and resends the same `DELAYED_24H` scan. Both copies reach
   `compensate`, both call `/pay`, and the passenger gets the money twice. Finance only notices at month end, when the
   provider's statement doesn't match the table.
   *Change:* key = `bag_tag + pnr`. `PutItem` with `attribute_not_exists` and status `PENDING`. Call `/pay` with that
   key as the provider's idempotency key. Then mark it `PAID`.
2. **A DLQ and partial batch failure, plus a timeout on the PSS call.**
   *Scenario:* one scan has a PNR the PSS doesn't know, and the call raises. The whole batch of 10 fails and is retried
   with no limit, so the 9 good scans are paid again on every retry until someone notices the provider's bill.
   *Change:* `ReportBatchItemFailures`, `maxReceiveCount` 5 with a DLQ and a DLQ-not-empty alarm, and a 2 s PSS timeout
   that sends the scan to review, not to retry.
3. **A person approves what the rules can't (HITL), and no PII in logs.**
   *Scenario:* a bag is scanned `DELAYED_24H` on a booking whose fare can't be read (or whose cap is in a different
   currency). The code pays `fare * 0.1` on whatever came back, and the passenger's name and email go to CloudWatch for ever.
   *Change:* any payment above a threshold, with a missing booking, or with a second claim for the same bag goes to a
   review queue (MANUAL_REVIEW) and isn't paid until approved. Logs carry `pnr`, `bag_tag` and the decision only, with 90-day retention.

## 3. One diagram correction: the hop from the queue to payment

```mermaid
flowchart LR
  Q["SQS: bag-events<br/>(maxReceiveCount 5)"] --> L2["Lambda: compensate<br/>(partial batch failure)"]
  Q -.->|"after 5 receives"| DLQ["DLQ + alarm"]
  L2 -->|"PSS read, 2 s timeout"| PSS["Booking API (PSS)"]
  L2 -->|"PutItem if not exists<br/>key = bag_tag + pnr"| T[("DynamoDB: payments<br/>PENDING / PAID")]
  T -->|"new PENDING, under threshold"| PAY["Payment provider<br/>(idempotency key = bag_tag + pnr)"]
  T -->|"over threshold / no booking / 2nd claim"| REV["Review queue: a person approves"]
  REV --> PAY
```

## 4. AI use

Drafted with an AI assistant (Claude Code). The prompt, in short: *"Apply rows 1-12 of
`day10/reviews/m10-readiness-review.template.md` to `day10/takehome/ARCHITECTURE.md`. Quote the design line each
finding rests on, give OK / RISK / MISSING, the three changes required before production with a concrete failure
scenario each, and one corrected hop in Mermaid."*

**Rejected:** the first suggestion for row 3 was "switch to a FIFO queue". I didn't use it as the fix. FIFO orders
scans per group, but it only deduplicates within 5 minutes, and a baggage-system resend can come later than that.
What actually stops a double payment is the idempotency key on the payment (change 1), with a stale-scan check
against the bag's last state. FIFO alone would only look safe.

Every quoted line was checked word for word against `ARCHITECTURE.md`.
