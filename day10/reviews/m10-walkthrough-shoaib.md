# Part B · 5-minute walkthrough (one per participant)

Participant: `shoaib`  ·  Run shown: `shoaib-d10-001`  ·  Branch: `day10-shoaib`  ·  Evidence note: `day10/design/m10-trace-shoaib.md`

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

Terminal ready before you start: `export AWS_PROFILE=accelya; source day10/scripts/env.sh shoaib`

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | `env.sh` output, `alarms.py` |
| 1-2 | One ticket, issue to projected settlement | the `insights.py trace` output for your PNR + its row in your settlement query |
| 2-3 | Every event ID accounted for | your reconciliation: every event ID OK; no over-refund |
| 3-4 | Two claims: idempotent replay and determinism | all replay outcomes + state unchanged; `determinism 3/3` |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | your backlog's top item |

## 0-1 · The estate and the scope

Show: `source day10/scripts/env.sh shoaib` then `python3 day9/scripts/alarms.py`

- **m4 batch:** an S3 `raw/` upload triggers the processor Lambda, which validates against 19 rules and routes rows to `validated/` or `quarantine/` with a balanced manifest.
- **m5 container:** a Fargate enrich job turns `validated/` CSVs into curated Parquet, partitioned by settlement date and airline.
- **m6-8 events:** API Gateway feeds a FIFO queue (group = PNR), and the decider Lambda handles each event: archive, idempotency check, pure `decide()`, the risk model for APPROVEs only, one DynamoDB transaction, then the decision to Firehose.
- **m10:** Glue tables over the archive, the decisions and the curated data, plus an Athena workgroup. No new data store.
- **Scope, said out loud:** the booking is **seeded** (the decider's `bookings.json`) and the settlement is **projected** (fare minus approved refund, no remittance matched). Both are backlog items.
- `alarms.py` today: **3 alarms, 0 in ALARM** (DLQ not empty, oldest message age > 300 s, queue depth > 50 for 3 min). The Day 9 dashboard isn't deployed today; its 4 alarms are on `day9-shoaib` (`ff67a3d`, `day9/template.yaml`).

## 1-2 · One ticket: KRC9ZG / 098-7700000165 (BUSINESS, scored)

Show: `python3 day9/scripts/insights.py trace 90 --run shoaib-d10-001` (all hops), then `--run shoaib-d10-001-KRC9ZG`

| Hop | Time (UTC) | message | correlation_id |
|---|---|---|---|
| m4 processor | 17:57:15 | `file.received` -> `zone.written` -> `file.processed` | `shoaib-d10-001-batch` |
| m5 enrich | 17:57:41-43 | `job.started` -> `partition.written` -> `job.finished` | `shoaib-d10-001-job` |
| m8 decider | 17:58:38 | `batch.archived` -> `inference.scored` -> `refund.decided` APPROVE R-BUSINESS | `shoaib-d10-001-KRC9ZG` |

Then: `python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement_by_ticket.sql --run shoaib-d10-001`
-> KRC9ZG: settlement 2026-12-18, fare 40233.25 INR, APPROVE R-BUSINESS, refund 40233.25, **projected net 0.00**.

Say: batch hops are file- and job-level. The per-ticket link is in the data (`source_key` carries the run id,
`event_id = <run>-<PNR>`), not the logs.

## 2-3 · Every event ID accounted for

Show: `11_reconcile.sql`, `12_over_refund.sql`, `14_settlement_totals.sql`, `bash day9/scripts/queues.sh`

- Reconcile **by ID**: 6 rows, **6 OK** (after the replay, 2 deliveries and still 1 decision each). No MISSING, EXTRA, OVERLAP or CONFLICT.
- Over-refund: **0 rows**.
- Totals for 2026-12-18 (INR): gross 138202.23, approved refunds 51718.73, **net 86483.50**, 1 awaiting review (77329.50 held, not deducted), 1 rejected.
- Queues: main queue, events DLQ and processor DLQ all **0**.
- Expected matched actual 6/6. The expected results come from the decider's own `decide()`, not hand-written.

## 3-4 · Two claims, kept apart

Show: `cat day10/capstone/runs/shoaib-d10-001-rp1.replay.json | head -40` (or the replay console output), then
`python3 day9/scripts/insights.py trace 30 --run shoaib-d10-001-rp1`, then `python3 day10/tests/run_tests.py`

- **Replay idempotency (this run, this state):** 6 events read from `archive/`, bodies byte-for-byte, group = PNR, a **new** dedup id `<event_id>-rp1`. Outcomes: **6/6 `refund.duplicate_skipped`**. Fingerprints before = after: idempotency `296ce65e37be`, tickets `7e4cfc0c89ce`, decisions `8ab98d9e3461`. Verdict **UNCHANGED**, judged only after all 6 outcomes plus the 60 s Firehose buffer.
- **Fresh-state determinism (local):** `determinism 3/3 -> DETERMINISTIC`. `decide()` and `risk` are pure, rules and ref data are pinned by sha256, money is Decimal, and a stored decision is re-emitted, never recomputed.

## 4-5 · One change before production, and the AI output I trusted least

**Change before production: lock down who can send to the refund queue.** The main FIFO queue has no resource
policy. Any principal in the account with `sqs:SendMessage` can put an event on it and skip API validation; my own
replay did exactly that as the sandbox user. The reference architecture says: deny `sqs:SendMessage` unless the
principal is the API Gateway integration role or the replay task role. Pair it with running `replay.py` as the
hop-10 Fargate task under that role, not from a laptop.

**AI output I trusted least: the capstone's wait-for-outcome step.** The assistant wrote it confidently, and it
was the one part that couldn't be tested offline. On the first live run it failed: Git Bash had rewritten `$LG`
(`/aws/lambda/...`) into a Windows path. I accepted the fix (build the log group name from `$L`) only after the
resumed run showed 6/6 and nothing was re-sent. **Rejected:** its first BUSINESS story (fares 15k-35k INR), because
the reference data has no BUSINESS fare under 40k on a single-ticket PNR. Checked against `bookings.json` and
replaced with 36k-49.5k (below the 50k high-value threshold).

## Questions you should expect from the reviewers (answers ready)

| Question | Answer | Evidence |
|---|---|---|
| Which step makes the replay safe? | **5b**: the idempotency table, keyed on `event_id` with the payload sha256. Same hash and `emitted = true` -> `refund.duplicate_skipped`, returned before 5d-5h (no model call, no commit, no emit). Different hash -> R-CONFLICT for a person. Plus a new `MessageDeduplicationId`, otherwise SQS drops the replay silently for 5 min. | `day8/src/decider/handler.py` (5b block), `replay.py` |
| What happens to a refund in MANUAL_REVIEW? | The ticket moves to REVIEW, the decision record keeps the held amount, and SNS delivers it to the review inbox queue (subscription filter `decision = MANUAL_REVIEW`; the notification has no amounts and a masked PNR). It is **not** deducted from settlement (`held_refund`, `awaiting_review_amount`) and stays on `15_open_reviews.sql` until a person decides. A second cancellation meanwhile gets R-DUPPENDING. Gap: no reviewer-outcome record yet. | query 13/14/15 output, `decide.py` |
| Where is the money DECIMAL? | CSV string -> Module 4 `decimal_places` rule -> Parquet `decimal(12,2)` -> event `fare_amount` as a string (the schema rejects floats) -> `decide()` uses `Decimal` ROUND_HALF_UP -> decision `refund_amount` as a string -> Athena `CAST(... AS DECIMAL(12,2))`, totals per currency. No float anywhere. | `decide.py::_money`, `cancellation-event.v1.json`, `sql/13-14` |
| Who can send to the queue? | Today: the API's integration role, and **any principal in the account with `sqs:SendMessage`** (no queue policy). That's my top backlog item: deny all but the API role and the replay task role. | `day8/template.yaml` (no `QueuePolicy` on `RefundEvents`) |
| What is the 3 a.m. alarm? | `accelya-m8-shoaib-dlq-not-empty`: DLQ visible > 0 for 1 period. A message exhausted its retries, so a PNR's refund is stuck and every later event for that PNR waits behind it. Runbook H4: read the trail (`event.dead_lettering` with error_type/error_code), fix, **then** redrive. `oldest-message-age > 300 s` is the early warning for the same thing. | `alarms.py`, alarm description |

## Backlog seeds (carry into `m10-backlog-shoaib.md` after the critique)

1. Queue resource policy: only the API role and the replay task role may send (above).
2. Booking events instead of seeded `bookings.json` (scope gap 1).
3. Remittance matching, turning the projected settlement into actual (scope gap 2).
4. Reviewer outcome record, so `15_open_reviews` can close reviews and settlement can deduct approved reviews.
5. Replay as the hop-10 Fargate task, sorted by `(pnr, cancellation_timestamp, event_id)` as the reference requires (mine sorts by arrival).
6. Per-ticket traceability on the batch side: a `correlation_id` column through validated/ and curated/, not per-row logs.
