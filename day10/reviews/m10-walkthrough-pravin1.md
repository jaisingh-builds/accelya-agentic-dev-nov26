# Part B · 5-minute walkthrough (one per participant)

Participant: `pravin1`  ·  Run shown: `pravin1-d10-001`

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
source day10/scripts/env.sh pravin1
python3 day9/scripts/alarms.py
```
- **m4 batch** `accelya-m4-pravin1`: a ticket-issue file lands in S3 `raw/`, the processor Lambda validates it against
  `validation_rules.json`, and writes `validated/` and `quarantine/` plus a balanced manifest.
- **m5 container** `accelya-m5-pravin1`: a one-shot Fargate enrich job turns `validated/` into curated Parquet,
  partitioned by `settlement_date` and `airline_code`.
- **m6-8 events + model** `accelya-m8-pravin1`: API (API key + schema) → FIFO queue, grouped per PNR → decider Lambda.
  The decider archives, checks idempotency, runs `decide()`, scores APPROVEs on `refund-risk-v1`, and writes to
  DynamoDB, Firehose `decisions/` and SNS.
- **m10 analytics** `accelya-m10-pravin1`: Glue tables `archive`, `decisions` and `curated_tickets` (partition
  projection, no crawler) plus an Athena workgroup with a 100 MB scan cut-off.
- **Alarms today:** `3 alarm(s), 0 in ALARM` (m8 dlq-not-empty, oldest-message-age, queue-depth). Day 10 doesn't
  deploy m9; my four m9 alarms (inference-error-rate, container-task-failed, decider-errors, batch-failures, checker
  4/4) are on `day9-pravin1`, commit `35358d9`.
- **Scope, said out loud:**
  - The booking is **seeded**: from `day8/src/decider/ref/bookings.json`, which both sides share. There are no booking events.
  - Settlement is **projected**: fare issued minus approved refund, before any remittance is matched.
  - Both are backlog items #1 and #2.

## 1-2 · One ticket: WK3DEG / 098-7700000001

```bash
python3 day9/scripts/insights.py trace 30 --run pravin1-d10-001          # m4 -> m5 -> m8
python3 day9/scripts/insights.py trace 30 --run pravin1-d10-001-WK3DEG
python3 day10/scripts/athena10.py day10/capstone/sql/13_projected_settlement.sql --run pravin1-d10-001
```
| Hop | Time (UTC) | message | correlation_id |
|---|---|---|---|
| s3 → processor | 11:00:43 | `file.received` | `pravin1-d10-001-batch` |
| processor → validated/ | 11:00:43 | `zone.written` (6), `file.processed` | `pravin1-d10-001-batch` |
| enrich → curated/ | 11:02:22 → 11:02:24 | `job.started` → `job.finished` (task exit 0) | `pravin1-d10-001-job` |
| decider → model | 11:03:13.614 | `inference.scored` auto_approve, refund-risk-v1 | `pravin1-d10-001-WK3DEG` |
| queue → decider | 11:03:13.825 | `refund.decided` APPROVE R-BUSINESS | `pravin1-d10-001-WK3DEG` |
| settlement (Athena) | – | D class, INR fare 44070.00, approved 44070.00, **net 0.00**, settles 2026-12-18 | – |

**The thin spot, said first:** hops 1-3 are file- and job-level. CloudWatch proves the file had 6 validated rows,
but only S3 or Athena (`curated_tickets.source_key`) proves WK3DEG was one of them.

## 2-3 · Every event ID accounted for

```bash
python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run pravin1-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run pravin1-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql --run pravin1-d10-001
bash day9/scripts/queues.sh
```
- **Reconcile by ID:** 6 rows, **6 OK** (0 MISSING / EXTRA / OVERLAP). The archive's `body.event_id` is matched to
  `decisions.event_id` with a FULL OUTER JOIN, not by count.
- **Over-refund:** **0 rows**.
- **Queues:** refund-events, its DLQ and the m4 DLQ are all 0 visible / 0 in flight, so there is nothing to explain.
- **Totals (2026-12-18, INR):**
  - 6 tickets: gross 160265.97, approved refunds 103426.23, **projected net 56839.74**.
  - That net is the SAVER residue (1124.75) plus MSUAK4's 55714.99, which is held for review and not deducted.

## 3-4 · Two claims, kept apart

```bash
python3 day10/capstone/replay.py --run pravin1-d10-001
python3 day10/tests/run_tests.py
```
- **Idempotent replay (this run, this state):**
  - 6 events sent from `archive/`, with MessageGroupId = PNR and new dedup ids.
  - Decider log: **6/6 `refund.duplicate_skipped`**.
  - Fingerprints identical before and after: idempotency 6 `350b6198d404c6f0` · tickets 6 `8762a3e09d2d3dc3` ·
    decisions/ 1 `2641a85810ea5b6f`. Verdict **UNCHANGED**.
  - Reconcile afterwards: 2 deliveries per event, still 1 decision each.
- **Fresh-state determinism (local):** `determinism 3/3 -> DETERMINISTIC`, both before and after the replay.
- **Why they are different claims:** the replay is safe because of state (step 5b finds an emitted record).
  Determinism holds without state: `decide()` is pure and the rules, ref data, code and model are pinned.

## 4-5 · Before production, and the AI output I trusted least

- **One thing I'd change before production:** put a queue policy on `refund-events.fifo` (backlog #7).
  - Today only the review and ops inboxes have one (`day8/template.yaml:274-277, 306-309`).
  - The API's role is scoped to `sqs:SendMessage` on that one queue (`day8/template.yaml:386-389`), but the queue
    itself accepts any principal in the account with an IAM grant. My own `replay.py` sends that way, past the API key
    and the schema.
  - Fix: allow the API role plus one dedicated replay role, nothing else.
- **The AI output I trusted least, and why:** `capstone_flow.py`, the AI-drafted flow script.
  1. Its first version picked the first six AI bookings without checking each row, and my local pre-check rejected
     one: line 7, rule R-12 (a fare class AI doesn't publish). I rejected that output and made it validate every
     candidate row before choosing it.
  2. The peer review found the bigger miss. Run it again with the same run id and it picks 6 new tickets, rewrites
     the same raw file and reports success from the old manifest, so two runs end up mixed under one correlation
     prefix. It ran once correctly, and that's exactly why I hadn't questioned it: the re-run guard is backlog #3.
  > `<pravin1: confirm or replace with your own example before presenting>`

---

## Answers ready for the expected questions

| Question | Answer (with where it lives) |
|---|---|
| Which step makes the replay safe? | **5b, idempotency.** Before any logic, the decider looks up `event_id` + payload sha256. Emitted → `refund.duplicate_skipped`, no write. Stored but not emitted → the STORED record is re-emitted, never re-decided. Same id, different payload → `R-CONFLICT` MANUAL_REVIEW. Shown: 6/6 skipped, fingerprints identical. |
| What happens to a refund in MANUAL_REVIEW? | The ticket goes to state REVIEW, and a notification goes via SNS to `accelya-m8-pravin1-review-inbox`, where **1 message is waiting now: MSUAK4**. Show it live with `python3 day8/scripts/inbox.py $INBOX`, but only once: it deletes what it prints. The amount is held, not deducted (query 13 `open_review_refund`, query 15). A later event for the ticket gets R-DUPPENDING; it never auto-approves. |
| Where is the money DECIMAL? | Everywhere it is touched. The API schema takes `fare_amount` as a 2-dp string. `decide()` uses `Decimal`, ROUND_HALF_UP to 0.01, returned as a string (`day8/src/decider/decide.py:60-61`). The enrich job writes Parquet `decimal(12,2)`. The SQL does `CAST(refund_amount AS DECIMAL(12,2))`, and my flow script compares with `Decimal`. No float. |
| Who can send to the queue? | Producers go through the API: API key, usage plan and schema validation, and its role may only `sqs:SendMessage` on `RefundEvents`. **The queue itself has no policy**, so any principal in the account with an IAM grant can send directly, as `replay.py` does. That's why the decider validates again (bad events become `R-INVALID`) and why the queue policy is my top fix. |
| What is the 3 a.m. alarm? | `accelya-m8-pravin1-dlq-not-empty`: a cancellation failed 5 receives (about 15 min) and has **no decision**, so money is stuck. Runbook: run the dead-letter trail query for its correlation_id, fix the cause, *then* redrive; never redrive first. The m9 `decider-errors` alarm (crash, timeout or throttle ≥ 1) is the other one I'd page on. `inference-error-rate` I would NOT page on at night: a no_model is still a safe decision (R-NOMODEL → a person). |
