# Take-home readiness check: baggage-delay compensation pipeline (proposal v0.9)

Participant: `snehal`  ·  Checklist: `day10/reviews/m10-readiness-review.template.md`, rows 1-12  ·  Input: `day10/takehome/ARCHITECTURE.md`

Each finding quotes the sentence of the design it rests on. Status: **OK** (shown), **RISK** (partly, or unsafe as written), **MISSING** (not in the design).

## 1. Findings table

| # | Area | Status | The design says | Why it matters |
|---|---|---|---|---|
| 1 | Correctness, scope | MISSING | "Testing: 'tested manually with five scans in dev'." | No automated or golden tests, so a rule change (the 24 h threshold, the 10 %, the cap) can't be shown to still pay the right amount. The scope is also unstated: nothing says which scan statuses are in or out. |
| 2 | Idempotency | MISSING | "Scans can arrive out of order and the baggage system resends on timeout." and "writes `{scan_id, pnr, passenger_name, email, amount}` to the `payments` table with `PutItem`" | A standard queue delivers at least once and the source resends, but `PutItem` is unconditional and the provider call has no idempotency key. The same `DELAYED_24H` scan can pay a passenger twice. |
| 3 | Ordering | MISSING | "SQS standard queue: bag-events" (diagram) and "Scans can arrive out of order" | A standard queue gives no order, and nothing compares scan times or keeps a state per bag. A late-arriving `DELAYED_24H` scan processed after the bag was delivered is paid anyway. |
| 4 | Money | RISK | "compensation = `fare * 0.1` (Python `float`), capped at 100 in the booking currency" | `float` is the wrong type for money and gives values like 12.350000000000001 with no stated rounding. "100 in the booking currency" is also ambiguous: 100 JPY and 100 USD are very different amounts. The stored record has `amount` but no currency. |
| 5 | Reconciliation | RISK | "A nightly job lists the payments table and emails finance a CSV." | It lists what the pipeline recorded, not what the provider paid. A row exists before the provider call and has no status, so a failed payment looks the same as a paid one, and nothing matches scans against payments. |
| 6 | Traceability | MISSING | "The **ingest** Lambda adds `received_at`" and "logs `print(f"paid {pnr} {passenger_name} {amount}")`" | There is no correlation id from the API to the payment, and the log line has no `scan_id`. One bag can't be followed from scan to payment, and a duplicate payment can't be told from a retry. |
| 7 | Failure paths | MISSING | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)." and "reads the booking from the PSS API (p99 4 s, no timeout configured)" | A single poison scan blocks and re-runs its whole batch of 10 until the queue's retention expires, and every other scan in the batch is paid again on each retry. With batch size 10 and a PSS p99 of 4 s, a batch can approach the 60 s timeout. No PSS or provider timeout is set. |
| 8 | Observability | MISSING | "Logs: retention 'never expire'. No alarms yet ('we will watch the dashboard')." | Nobody is paged when payments stop, fail or pile up, and logs grow forever. `print` gives no levels and no structure. |
| 9 | Security | MISSING | "both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" and "`print(f"paid {pnr} {passenger_name} {amount}")`" | Full-access managed policies on a shared role mean the ingest Lambda (internet-facing) can read and change every table and queue. Passenger names, emails and amounts end up in the logs and in a CSV sent by email. |
| 10 | Cost | RISK | "Cost: 'Lambda is cheap'." | No estimate. Every bag scan of every status is queued and invoked although only `DELAYED_24H` pays, and each invocation can wait up to 4 s on the PSS. Logs never expire. |
| 11 | HITL | MISSING | "calls the payment provider (`POST /pay`)" straight after the write | Money moves automatically for every case. No review above an amount, no way to hold a doubtful case, no named person who sees exceptions. |
| 12 | AI use | MISSING | (the document does not mention how rules, code or tests were produced) | Nothing shows whether the 24 h, 10 % and 100 rules, or the code, were AI-assisted or reviewed. This row is scored on the proposal's own record, which has none. |
| 13 | Deployment (extra) | RISK | "Deployment: console, one account for dev and prod. Rules (the 24 h threshold, 10 %, the cap) are constants in the code." | A console change in the same account that pays real passengers can't be reviewed or rolled back, and changing a rule means a code change and a redeploy. |

## 2. The three changes I would require before production

**1. Make the payment effect happen exactly once, and make failures visible.**
*The failure it prevents:* the baggage system times out and resends a `DELAYED_24H` scan, or the 7th scan of a batch of 10 raises, so SQS retries the whole batch. Scans 1 to 6 are paid a second time, the design shows no idempotency key on the provider call, so the provider can accept both, and finance finds the duplicates the next morning in the nightly CSV (or the passenger calls). *The change:* write a conditional `PutItem` on `scan_id` (`attribute_not_exists`) before the provider call; send the provider call an idempotency key equal to `scan_id`; record a status (`PENDING`, `PAID`, `FAILED`); set a timeout on the PSS and provider calls; return partial batch failures; set `maxReceiveCount` with a DLQ; and alarm on DLQ depth and oldest message age.

**2. Correct money and ordering, with a human in the loop for large or doubtful amounts.**
*The failure it prevents:* a delayed-bag scan is followed by a "delivered" scan, but the two reach the consumer in the opposite order (a standard queue allows it), so a passenger whose bag has already arrived gets paid; or a fare in a low-value currency hits the "100" cap that was meant for another currency; or `fare * 0.1` as a float gives an amount the provider rejects or that is a cent off, and reconciliation breaks. Finance and the passenger notice. *The change:* use `Decimal` with ROUND_HALF_UP and store the currency; keep the rule values (threshold, percentage, cap per currency) in versioned configuration, not constants; keep a per-bag state and compare scan times (a stale scan never moves a bag); and send amounts above a threshold to a MANUAL_REVIEW queue with a named reviewer.

**3. Least privilege and no passenger data in logs or exports.**
*The failure it prevents:* the internet-facing ingest Lambda shares a role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`, so a bug or a stolen API key lets someone read or rewrite every payment record; meanwhile `paid {pnr} {passenger_name} {amount}` writes names and amounts into logs that never expire, and the nightly CSV carries names and emails by email. Security, or the privacy regulator, notices after a leak. *The change:* one role per Lambda with named actions on specific table and queue ARNs; log identifiers and counts only (`scan_id`, `pnr`, a correlation id, never the name or email); store the minimum passenger data and deliver the finance report through a restricted location, not by email.

## 3. One diagram correction

The hop I would change is `compensate -> payments table -> payment provider`, which today is one unchecked call chain with no status, no timeout and no DLQ:

```mermaid
flowchart LR
  Q["SQS FIFO: bag-events (group = bag tag)"] -->|"batch, partial failures"| L2["Lambda: compensate (timeouts set)"]
  Q -. "maxReceiveCount" .-> DLQ["DLQ + alarm"]
  L2 -->|"1 conditional PutItem scan_id (attribute_not_exists), status PENDING"| T[("DynamoDB: payments")]
  L2 -->|"2 POST /pay with Idempotency-Key = scan_id"| PAY["Payment provider API"]
  L2 -->|"3 UpdateItem status PAID or FAILED"| T
  L2 -->|"amount over threshold"| REV["Review queue (person)"]
```

## 4. AI use

I drafted this take-home with Devin (an AI assistant). The prompt was, in substance: *"Apply the 12-row readiness checklist in `day10/reviews/m10-readiness-review.template.md` to `day10/takehome/ARCHITECTURE.md` and write `day10/takehome/readiness-snehal.md` as `day10/takehome/README.md` describes: a findings table with quotes, three required changes with failure scenarios, one diagram correction, and an AI-use note."* Every quoted sentence was checked against `ARCHITECTURE.md`.

Findings the assistant proposed that I kept, rejected or changed, and why:
TODO(snehal): write this part in your own words after reading the table above. For each of the 13 rows, say whether
you agree. Two judgment calls to decide: (a) whether row 12 ("AI use") is fair to score on a design document that
says nothing about it, and (b) whether the extra "Deployment" row belongs in the table at all. If you disagree with
a finding, delete or change it and note why here, because the README scores this section.
