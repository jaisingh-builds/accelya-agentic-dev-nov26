# Take-home readiness check: baggage-delay compensation pipeline (proposal v0.9)

Reviewer: `shoaib`  ·  Design: `day10/takehome/ARCHITECTURE.md`  ·  Checklist: `day10/reviews/m10-readiness-review.template.md` rows 1-12

**Verdict: not ready.** The design pays real money automatically from an at-least-once, unordered event stream,
with no idempotency, float money, no dead-letter path and no alarm. A single baggage-system resend can pay a
passenger twice, and a single slow PSS call can re-pay a whole batch, with nobody alerted. Of the 12 rows,
11 are MISSING or RISK and none is OK.

## 1. Findings table

| # | Area | Status | The design line it rests on | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | MISSING | "Testing: \"tested manually with five scans in dev\"." | No golden or automated tests, so nothing pins the rule (status `DELAYED_24H`, 10 %, cap). The scope is unclear too: one bag with several `DELAYED_24H` scans, one passenger with two delayed bags, a bag delayed on a multi-leg trip: are they one payment or several? "Five scans" can't have covered resends, out-of-order scans or a failed payment. |
| 2 | Idempotency | MISSING | "the baggage system resends on timeout" · "SQS standard queue: bag-events" · "writes ... to the `payments` table with `PutItem`" · "calls the payment provider (`POST /pay`)" | Three sources of duplicates, none handled. (a) The producer resends. (b) A standard queue delivers at least once. (c) "the whole batch fails and SQS retries it" re-runs the scans that already succeeded. `PutItem` has no condition and `POST /pay` has no idempotency key, so every duplicate becomes a second payment. No key defines "this compensation", such as (bag tag, PNR, claim type). |
| 3 | Ordering | RISK | "Scans can arrive out of order" · "SQS standard queue" | A standard queue doesn't preserve order, and the design keeps no per-bag state. A `DELAYED_24H` scan processed after a later `DELIVERED` scan for the same bag still pays. The decision depends on arrival order, not on the bag's scan time. There is no stale-event rule (compare the scan timestamp with the last one seen for that bag). |
| 4 | Money | MISSING | "computes compensation = `fare * 0.1` (Python `float`), capped at 100 in the booking currency" | Float money: `0.1` has no exact binary representation, so amounts drift (e.g. `1234.45 * 0.1` = `123.44500000000001`) and rounding is undefined. "100 in the booking currency" is one number for every currency: 100 INR (about 1 USD) and 100 USD (about 8,300 INR) are both "the cap". Not a policy, a bug. No currency is stored with the amount in the `payments` item either. |
| 5 | Reconciliation | MISSING | "A nightly job lists the payments table and emails finance a CSV." | It lists what *we wrote*, not what the provider *paid*. Nothing matches payments to provider transactions, or eligible scans to payments, by ID. The row is written before `POST /pay`, so a failed payment still appears in finance's CSV as paid. Counting rows can't detect a double payment or a missed one. |
| 6 | Traceability | MISSING | "The **ingest** Lambda adds `received_at` and forwards" · "logs `print(f\"paid {pnr} ...\")`" | No correlation ID from the scan through ingest, queue, compensate, PSS and the payment provider. `print` gives unstructured lines with no scan_id, bag tag, provider transaction ID or level, so one bag's journey can't be followed from CloudWatch, and the provider's records can't be tied back to a scan. |
| 7 | Failure paths | MISSING | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)" · "reads the booking from the PSS API (p99 4 s, no timeout configured)" · "batch size 10, timeout 60 s" | A poison scan is retried until the queue's retention period (default 4 days) and then silently deleted. That's a passenger never compensated, with no trail. With no PSS timeout, 10 records × a slow tail can exceed the 60 s function timeout, which fails the whole batch, so the records already paid are paid again on retry. There is no defined behaviour for a provider error or timeout after the row is written. |
| 8 | Observability | MISSING | "No alarms yet (\"we will watch the dashboard\")." | Nobody watches a dashboard at 3 a.m. Missing at minimum: queue age of oldest message, DLQ depth (there is no DLQ), Lambda errors and throttles, payment-provider error rate, and payments per hour against a baseline (double-payment detection). None has a runbook line or an owner. |
| 9 | Security | MISSING | "both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" · "writes `{scan_id, pnr, passenger_name, email, amount}`" · "logs `print(f\"paid {pnr} {passenger_name} {amount}\")`" · "emails finance a CSV" | One shared role with full access to every table and queue in the account: the internet-facing ingest Lambda can delete the payments table. PII is in three places it doesn't need to be: the name and email in the payments table, the name and amount in the logs (kept forever: "retention \"never expire\""), and a CSV of names and amounts sent by email. API-key auth on `/scan` is a shared secret with no producer identity; anyone holding it can trigger payments. |
| 10 | Cost | RISK | "Cost: \"Lambda is cheap\"." · "Logs: retention \"never expire\"." · "A nightly job lists the payments table" | The real cost risk is the retry loop, not Lambda: with no DLQ a failing batch retries for days, re-invoking Lambda, re-calling PSS and re-calling the payment provider (which may charge per call, and pays out each time). Logs that never expire grow forever. "Lists the payments table" nightly is a full Scan that grows with history. The function waits synchronously on PSS (p99 4 s) and is billed for the wait. |
| 11 | HITL | MISSING | "pay the passenger an interim compensation automatically" · "calls the payment provider (`POST /pay`)" | Every eligible scan pays with no human path: no review threshold, no hold for anomalies (a second payment for the same PNR, a PSS fare mismatch, a booking not found), no reviewer queue. Payments can't be stopped short of disabling the function. |
| 12 | AI use and change control | MISSING | "Deployment: console, one account for dev and prod. Rules (the 24 h threshold, 10 %, the cap) are constants in the code." | The design doesn't say how its rules were derived or reviewed (no prompts, no record of an AI or human decision). Rules as code constants, plus console deploys to a shared dev/prod account, mean a change to 10 % or the cap goes live with no review, no diff of past decisions and no audit trail. Nothing pins which rule version paid a given claim. |

## 2. The three changes I would require before production

**1. End-to-end idempotency on the payment, keyed by the claim, not the message.**
Define `claim_id` = hash(bag tag, PNR, claim type). In compensate: a DynamoDB conditional write
(`attribute_not_exists(claim_id)`) that records the claim as `PENDING` with the computed amount. Then
`POST /pay` with `Idempotency-Key: claim_id`, then update to `PAID` with the provider transaction ID. Use
`ReportBatchItemFailures` so one failure retries one record, not ten.
*Failure it prevents:* the baggage system times out and resends the `DELAYED_24H` scan for bag AI123456. Both
copies reach compensate in different batches; two `PutItem`s succeed and two `POST /pay` calls pay the passenger
twice. Today nobody notices: the nightly CSV shows two plausible rows. Finance finds it weeks later in the
provider statement, or the passenger mentions it. With the change, the second copy hits the condition and is
logged as a duplicate, and the provider dedups on the key even if our write raced.

**2. Money as Decimal, with a per-currency cap from versioned config.**
`Decimal(fare) * Decimal("0.10")`, quantized to the currency's minor units with ROUND_HALF_UP. The cap is a table
per currency (e.g. `{"USD": "100.00", "INR": "8300.00"}`) in a reviewed config file whose sha256 is stored on every
payment. Store `amount` and `currency` as strings.
*Failure it prevents:* an INR passenger with a 45,000 INR fare is owed 4,500 INR, but "capped at 100 in the booking
currency" pays 100 INR (about 1 USD) while a USD passenger gets 100 USD. Every INR, JPY or AED claim is wrong,
silently. Nobody notices until complaints arrive, because the code did exactly what the constant said. Float
drift separately makes amounts differ by fractions that never reconcile with the provider's.

**3. A real failure path: DLQ, bounded retries, timeouts, and an alarm that pages.**
`maxReceiveCount` 5 with a DLQ. A PSS client timeout (e.g. 2 s, so 10 × (1 + 2) s fits in the 60 s function
timeout). Partial batch responses. An alarm on DLQ depth > 0 and on oldest message age, each with a runbook line
and an owner. Log `event.dead_lettering` with scan_id and error type on the last attempt.
*Failure it prevents:* PSS degrades to 8 s responses. A batch of 10 runs past 60 s, the function times out, and
SQS retries the whole batch, re-paying the records that had already called `POST /pay`. That loops for 4 days
until retention silently deletes the messages: some passengers paid many times, others never. Today nobody is
alerted ("we will watch the dashboard"); with the change, the first message to exhaust its retries pages on-call
and the DLQ keeps it for a decision.

*Next after these three:* least-privilege roles per Lambda, PII removed from the table, logs and email (row 9),
and reconciliation against the provider by claim_id (row 5).

## 3. One diagram correction: the compensate hop

Today: `SQS standard -> Lambda compensate -> PutItem -> POST /pay`, with no DLQ, no state and no idempotency.
Corrected:

```mermaid
flowchart LR
  Q["SQS bag-events (maxReceiveCount 5)"] -->|"batch, ReportBatchItemFailures"| L2["Lambda: compensate"]
  Q -.->|"after 5 receives"| DLQ["DLQ bag-events-dlq (alarm: depth > 0)"]
  L2 -->|"GetItem bag state: last scan_ts"| S[("DynamoDB: bag_state")]
  L2 -->|"read booking, timeout 2 s"| PSS["Booking API (PSS)"]
  L2 -->|"1. conditional Put claim_id PENDING (no name/email)"| T[("DynamoDB: claims")]
  L2 -->|"2. POST /pay, Idempotency-Key: claim_id"| PAY["Payment provider API"]
  L2 -->|"3. Update claim_id PAID + provider_txn_id"| T
  L2 -->|"JSON logs: correlation_id, claim_id, outcome (no PII)"| LOGS["CloudWatch Logs (30 days)"]
```

What changed on this hop: duplicates stop at the conditional write (and at the provider's idempotency key). A
stale scan is rejected against `bag_state`. A slow PSS fails fast instead of timing out the batch. One bad record
goes to the DLQ instead of looping for 4 days. The written row says PENDING until the provider confirms, so the
nightly report can't call a failed payment "paid".

## 4. AI use

Assistant: Claude Code (in VS Code), in the same session that built my capstone. Prompt, verbatim:

> prepare the take-home readiness file

The assistant read `day10/takehome/README.md`, `ARCHITECTURE.md` and the checklist template, and drafted this file.

**Findings I rejected, and why:**

- *"Replace the standard queue with SQS FIFO (group = bag tag) to fix duplicates and ordering."* Rejected as a
  requirement. FIFO dedup only covers 5 minutes and the same message ID, and a producer resend after a timeout
  can arrive later with a new ID. Ordering per bag is better handled by a stale-scan check against `bag_state`.
  The fix that stops the money going out twice is idempotency on the claim (change 1), and FIFO is optional on top.
- *"Replace API-key auth with mTLS or IAM as a top-three change."* Kept as a row-9 RISK, not a top-three change:
  the producer is the airline's own baggage system. The concrete money failures (double payment, wrong cap,
  retry loop) are the bigger risk to fix first.

> TODO before submitting (individual work): re-read every row and change anything you don't agree with. Keep or
> replace the two rejected findings above with your own judgement: the take-home asks which findings YOU rejected.
