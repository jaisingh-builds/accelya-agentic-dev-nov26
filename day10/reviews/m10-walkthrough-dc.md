# Part B · 5-minute walkthrough (one per participant)

Participant: `dc`  ·  Run shown: `dc-d10-001`

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | `env.sh` output, `alarms.py` |
| 1-2 | One ticket, issue to projected settlement | the `insights.py trace` output for your PNR + its row in your settlement query |
| 2-3 | Every event ID accounted for | your reconciliation: every event ID OK; no over-refund |
| 3-4 | Two claims: idempotent replay and determinism | all replay outcomes + state unchanged; `determinism 3/3` |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | your backlog's top item |

---

## 0-1 · The estate and the scope

```bash
source day10/scripts/env.sh dc
python3 day9/scripts/alarms.py
```
- **m4 batch** `accelya-m4-dc`: the S3 `raw/` ticket-issue file -> processor Lambda -> `validated/` and `quarantine/` + a balanced manifest.
- **m5 container** `accelya-m5-dc`: the Fargate enrich job -> curated Parquet, partitioned by `settlement_date`/`airline_code`.
- **m6-8 events + model** `accelya-m8-dc`: API (schema-validated, API key) -> FIFO queue (per PNR) -> decider Lambda (archive, idempotency, `decide()`, model score) -> DynamoDB + Firehose `decisions/` + SNS.
- **m10 analytics** `accelya-m10-dc`: Glue tables (archive, decisions, curated_tickets) + an Athena workgroup.
- **Alarms:** `3 alarm(s), 0 in ALARM` (the m8 dlq-not-empty, queue-depth, oldest-message-age). Day 10 doesn't deploy the m9 stack; the four m9 alarms and the dashboard are on branch `feature/my-branch-deepak-day9`.
- **Scope, said out loud:** the booking is **seeded** (`day8/src/decider/ref/bookings.json`, shared by both sides; no booking events). Settlement is **projected** (fare issued minus approved refund, before remittance). Both are in the backlog.

## 1-2 · One ticket: BBCJCE / 098-7700000114

```bash
python3 day9/scripts/insights.py trace 30 --run dc-d10-001          # m4 -> m5 -> m8
python3 day9/scripts/insights.py trace 30 --run dc-d10-001-BBCJCE
python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement.sql --run dc-d10-001
```
| Hop | Time (UTC) | message | correlation_id |
|---|---|---|---|
| s3 -> processor | 07:42:37 | `file.received` | `dc-d10-001-batch` |
| processor -> validated/ | 07:42:38 | `zone.written`, `file.processed` | `dc-d10-001-batch` |
| enrich -> curated/ | 07:43:07 -> 07:43:41 | `job.started` -> `job.finished` | `dc-d10-001-job` |
| queue -> decider | 07:44:31 | `batch.archived`, `refund.decided` MANUAL_REVIEW R-HIGHVALUE | `dc-d10-001-BBCJCE` |
| settlement (Athena) | – | INR fare 79923.25, approved 0.00, **open 79923.25**, net 79923.25, settles 2026-12-18 | – |

The ticket is never scored: R-HIGHVALUE sends it to a person before the model. The 5 APPROVEs were scored (`inference.scored`), with no `inference.failed`, because the flow warms the endpoint first.

## 2-3 · Every event ID accounted for

```bash
python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run dc-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run dc-d10-001
bash day9/scripts/queues.sh
```
- **Reconcile by ID:** 6 rows, **6 OK** (0 MISSING / EXTRA / OVERLAP), matched by `event_id`.
- **Over-refund:** **0 rows**.
- **Queues:** refund-events, its DLQ and the m4 DLQ all at 0 / 0, so there is nothing to explain.
- **Totals (14):** INR gross 112979.50, approved refunds 30154.94, net 82824.56, 1 review open (79923.25).

## 3-4 · Two claims, kept apart

```bash
python3 day10/capstone/replay.py --run dc-d10-001
python3 day10/tests/run_tests.py
```
- **Idempotent replay (this run, this state):** 6 sent from the archive, **6/6 `refund.duplicate_skipped`**. The fingerprints before and after are identical:
  - idempotency 6 `be6be13c873ca04a`
  - tickets 6 `92d9ad31fa5e6328`
  - decisions 6 `8685b5fa54d2a3e6`

  Verdict: **UNCHANGED**. Reconcile afterwards: 2 deliveries per event, still 1 decision each.
- **Fresh-state determinism (local):** `determinism 3/3 -> DETERMINISTIC`.

## 4-5 · Before production, and the AI output I trusted least

- **One thing I'd change before production:** `<dc: your backlog's top item>`
- **The AI output I trusted least, and why:** `<dc: your call>`

---

## Answers ready for the expected questions

| Question | Answer (with where it lives) |
|---|---|
| Which step makes the replay safe? | **5b, idempotency.** The decider looks up `event_id` + payload hash in the idempotency table. A stored decision that has been emitted gives `refund.duplicate_skipped` before any state write or emit. A stored decision that has *not* been emitted is re-emitted from the stored record, never decided again. Proven by the replay: 6/6 skipped, fingerprints identical. |
| What happens to a refund in MANUAL_REVIEW? | The ticket goes to state REVIEW, and a notification goes to the review inbox (SNS -> `accelya-m8-dc-review-inbox`). The refund amount is kept for the reviewer but **not deducted**: query 13 shows it under `open_review`. A later event for the same ticket gets R-DUPPENDING; it never auto-approves. |
| Where is the money DECIMAL? | Everywhere money is touched: `decide()` uses `Decimal` with `ROUND_HALF_UP` and returns strings. The enrich job stores `fare_amount` as `Decimal` in Parquet `decimal(12,2)`. The SQL uses `CAST(refund_amount AS DECIMAL(12,2))`. The API schema takes the fare as a string (`^[0-9]{1,9}\.[0-9]{2}$`). No float anywhere. |
| Who can send to the queue? | Producers go through the API. API Gateway has `ApiKeyRequired: true` and a usage plan, and it validates the body against the schema. Its role allows only `sqs:SendMessage` on `RefundEvents`. **But the refund-events queue has no queue policy** (only the review and ops inboxes do, and those allow just their SNS topic). So any principal in the account with an IAM `sqs:SendMessage` grant can bypass the API and the schema; that is how `replay.py` sends, and it is why the decider re-validates (5c, R-INVALID). Backlog candidate: a queue policy that allows only the API role and a dedicated replay role. |
| What is the 3 a.m. alarm? | `accelya-m8-dc-dlq-not-empty`: a cancellation that failed 5 times has no decision. Runbook H4: read the trail, fix, *then* redrive. On Day 9 my m9 set adds decider-errors and batch-failures. `<dc: which one you page on at night - from your m9 Lab 1 note>` |
