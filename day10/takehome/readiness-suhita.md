# Take-home readiness check · baggage-delay compensation pipeline (proposal v0.9)

Reviewer: `suhita`  ·  Applied: `day10/reviews/m10-readiness-review.template.md`, rows 1-12  ·  Subject: `day10/takehome/ARCHITECTURE.md`

Verdict: **not ready.** The design pays real money automatically, and the flow has no idempotency, no failure path, no
alarm and one over-broad role. Each finding quotes the proposal; OK / RISK / MISSING is my reading of that quote.

## 1. Findings table

| # | Area | Status | The sentence it rests on | Why |
|---|---|---|---|---|
| 1 | Correctness and scope | MISSING | "tested manually with five scans in dev" | Five manual scans prove nothing about resends, out-of-order scans, a slow PSS or a provider failure. No golden test, no expected-decision file, no determinism check. The rules ("the 24 h threshold, 10 %, the cap") are "constants in the code", so a rule change is a code release with no test that pins the old and new answers |
| 2 | Idempotency | MISSING | "the baggage system resends on timeout" … "SQS standard queue" … "`PutItem`" … "calls the payment provider (`POST /pay`)" | Standard SQS is at-least-once and the sender resends, so the same `DELAYED_24H` scan arrives twice. `PutItem` overwrites silently (no condition), and `POST /pay` carries no idempotency key. The passenger is paid twice and the table shows one row |
| 3 | Ordering | RISK | "Scans can arrive out of order" | A late `DELAYED_24H` scan can be processed after the bag's `DELIVERED` scan, so a bag that already arrived is compensated. The standard queue has no per-bag order and the design never compares scan times or keeps bag state (the `received_at` it adds is the arrival time, not the scan time) |
| 4 | Money | MISSING | "compensation = `fare * 0.1` (Python `float`), capped at 100 in the booking currency" | Float money (0.1 is not exact in binary), no rounding rule, a cap of "100" with no currency conversion (100 JPY vs 100 USD) and no minimum. Also the order is write-then-call: the table says `amount` was paid before the provider has answered, and the provider's result is never stored |
| 5 | Reconciliation | MISSING | "A nightly job lists the payments table and emails finance a CSV" | There is no match of scan IDs sent against payments made, and no match of payments made against what the provider actually settled. Finance gets a list of what we *think* we paid, by e-mail, with passenger names and e-mails in it. A lost or double payment is invisible until a passenger complains |
| 6 | Traceability | MISSING | "`print(f"paid {pnr} {passenger_name} {amount}")`" | No correlation ID from `/scan` to the payment; one unstructured line, only on success. A failure on the PSS or provider hop leaves no trace to follow. (`scan_id` exists, but it is not in any log line) |
| 7 | Failure paths | MISSING | "On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)" | Two bad failure modes. (a) One poison scan fails its batch of 10 forever: no DLQ, no limit. (b) Retrying the *whole* batch repays the nine scans that already succeeded. The PSS call has "p99 4 s, no timeout configured": 10 sequential calls near 4 s approach the 60 s function timeout, so a slow PSS makes the batch time out and replay |
| 8 | Observability | MISSING | "No alarms yet ("we will watch the dashboard")" and "retention 'never expire'" | Nobody is paged at 3 a.m. when payments stop or double. No DLQ, so no DLQ alarm; no queue-age alarm; no alarm on provider errors. Logs never expire: a cost and a data-retention problem at once |
| 9 | Security | MISSING | "both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`" | Least privilege fails twice: managed full-access policies, and one role for two functions (ingest only needs to send to one queue, compensate only to read it and write one table). Passenger name and e-mail are stored in the `payments` table and one is logged: PII that the design does not need to hold. `/scan` is protected by an API key only |
| 10 | Cost | MISSING | "Lambda is cheap" | No estimate and no WATCH list. Concretely: log retention never expires, the nightly full-table list grows with every payment, and the PSS call time is billed on the Lambda (up to 4 s per scan at p99) |
| 11 | HITL | MISSING | "automatically" … "capped at 100" | The only control on money is a cap. No review for a repeat claimant, a big batch of delayed bags (a baggage-system fault could report thousands as `DELAYED_24H`), or a failed provider call. No human can hold or reverse a payment |
| 12 | AI use | OK (not stated) | – | The proposal does not claim any AI component; nothing to check here. A reviewer cannot score it above 1 without the prompts and outputs the proposal does not include |

## 2. The three changes I would require before production

1. **Make a payment happen once.** Deterministic `payment_id` from `scan_id` + `pnr`; a conditional write (`attribute_not_exists`) *before* the call; the same id as the idempotency key to `/pay`; store the provider's answer. Use a FIFO queue grouped by bag so scans for one bag are ordered, and ignore a `DELAYED_24H` older than the bag's latest scan.
   *Failure it prevents:* the baggage system times out and resends scan S-123 at 02:10; the queue delivers both; the passenger receives 2 x 100 and finance sees one row in the nightly CSV. The passenger notices a double payment weeks later (or an auditor does); nobody inside the company notices.
2. **Give failure a path and an alarm.** Partial batch response (`ReportBatchItemFailures`) so only the failed scan is retried; `maxReceiveCount` and a DLQ; an explicit timeout on the PSS call (shorter than the function timeout divided by the batch size); alarms on DLQ not empty, oldest message age and provider error rate, each with a runbook line.
   *Failure it prevents:* one scan with a malformed `pnr` fails every delivery of its batch of 10, forever. The other nine are repaid on every retry, the queue ages, and "we will watch the dashboard" means nobody sees it before the weekend.
3. **Handle money and personal data properly.** `Decimal` with `ROUND_HALF_UP` and a per-currency cap; keep names and e-mails out of the table, the logs and the nightly CSV (identifiers and amounts only); one scoped role per function (named actions on named ARNs); separate dev and prod accounts; retention set on every log group.
   *Failure it prevents:* a cap of "100" paid in a low-value currency overpays tenfold; a CSV with passenger e-mails goes to the wrong mailbox; a bug in dev run with the prod role deletes the payments table. Finance or the data-protection officer notices after the fact.

## 3. One diagram correction

The hop I would change is **compensate -> payment provider**: today it is a bare call after a table write. The corrected hop
records intent first, calls with an idempotency key, and sends anything uncertain to a person.

```mermaid
flowchart LR
  Q["SQS FIFO: bag-events (group = bag id)"] --> L2["Lambda: compensate (partial batch response)"]
  Q -. "after 5 receives" .-> DLQ["DLQ + alarm"]
  L2 -->|"1. conditional PutItem(payment_id) - skip if it exists"| T[("DynamoDB: payments")]
  L2 -->|"2. POST /pay (Idempotency-Key = payment_id, timeout 5 s)"| PAY["Payment provider API"]
  L2 -->|"3. store the provider's answer"| T
  L2 -->|"over cap / repeat claimant / provider uncertain"| REV["Review queue (a person decides)"]
```

## 4. AI use

I used an assistant (Claude Code) to draft this note from `ARCHITECTURE.md` and the checklist template.

Prompt used: "Apply the 12-row readiness checklist to `day10/takehome/ARCHITECTURE.md`. For each row give OK / RISK /
MISSING, quote the sentence the finding rests on, and say why. Then give the three changes you would require before
production, each with the concrete failure it prevents (what arrives, what goes wrong, who notices). Then one Mermaid
correction. Quote the design; do not invent facts it does not state."

Findings I rejected, and why: _to be written by me after I check each finding against the text of `ARCHITECTURE.md` (rule:
"they said so" is not evidence; I will strike or soften any row where my quote does not support the claim)._
