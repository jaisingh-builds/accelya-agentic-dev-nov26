# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `amol`  ·  Run: `amol-d10-001`  ·  PNR traced: `KT9YF9`  ·  Ticket: `098-7700000162`

Live run 2026-12-10 (UTC) in the sandbox (`us-east-1`): stacks `accelya-m4-amol`, `accelya-m5-amol`,
`accelya-m8-amol` (model `refund-risk-v1`), `accelya-m10-amol`. Every value below is pasted from a command output.

**Scope, said out loud:** the booking is SEEDED from `day8/src/decider/ref/bookings.json` (no booking events on a
queue), and settlement is PROJECTED (fare issued minus approved refund; no remittance matched). Both are backlog items.

**R1, the run:** `python3 day10/capstone/capstone_flow.py --run amol-d10-001`

```
[issue  ] ticket_issue_AI_2026-12-10_amol-d10-001.csv: 6 rows, all validate against day4/src/processor/rules/validation_rules.json
[batch  ] manifest: accepted, validated=6 flagged=0 balanced
[wire   ] copied validated/business_date=2026-12-10/ticket_issue_AI_2026-12-10_amol-d10-001.csv  m4 bucket -> m5 bucket
[enrich ] STOPPED, exit 0: curated Parquet rebuilt
[warm   ] endpoint warmed            (round 1: ~6.7 s cold, round 2: ~0.4 s)
[cancel ] 6 x POST, HTTP 200
[decided] amol-d10-001-CSYDBD    APPROVE       R-FLEX
[decided] amol-d10-001-373FLL    APPROVE       R-FLEX
[decided] amol-d10-001-29GCSP    APPROVE       R-SAVER
[decided] amol-d10-001-QAAV7T    APPROVE       R-BUSINESS
[decided] amol-d10-001-KT9YF9    MANUAL_REVIEW R-HIGHVALUE
[decided] amol-d10-001-BZPVS5    REJECT        R-NOSHOW
```

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

`python3 day9/scripts/insights.py trace 30 --run amol-d10-001` returned 51 rows across 3 log groups (m4, m5, m8).
`--run amol-d10-001-KT9YF9` returned 2 rows (`batch.archived`, `refund.decided`).

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 03:37:23 | `/aws/lambda/accelya-m4-amol-processor` | `file.received` | `amol-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 03:37:23 | `/aws/lambda/accelya-m4-amol-processor` | `zone.written` | `amol-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 03:37:52 | `/ecs/accelya-m5-amol-enrich` | `job.finished` | `amol-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 03:38:39 | `/aws/lambda/accelya-m8-amol-refund-decider` | `refund.decided` | `amol-d10-001-KT9YF9` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | not scored: R-HIGHVALUE is already a review. For an APPROVE, e.g. QAAV7T: 03:38:38 `inference.scored`, `amol-d10-001-QAAV7T` | | | |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | `13_settlement.sql`: KT9YF9 fare 77329.50, MANUAL_REVIEW, approved 0.00, awaiting 77329.50, net 77329.50 | – |

**Where the trace is thinnest:** hops 1-3 carry the file's and the job's id (`-batch`, `-job`), not the PNR, so
"find KT9YF9 in the batch" means joining on the file name. To make it per PNR, the processor and the job would log
one line per record with the PNR's correlation id. With six tickets that's cheap. With 600 tickets per file it's 600
lines per hop and costs more in log ingestion. I'd keep it file-level and use `curated_tickets.source_key` /
`source_line` to get from a PNR to its file.

## 2. Reconcile and settle (Lab 2)

`python3 day10/scripts/athena10.py day10/capstone/sql/<q>.sql --run amol-d10-001`

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID | 6 rows, 6 OK: each event 1 message, 1 decision, 1 record. No MISSING / EXTRA / OVERLAP | yes: every event ID matched by ID. `queues.sh`: events queue, its DLQ and the m4 DLQ all 0 visible / 0 in flight |
| 12 over-refund (expect 0 rows) | 0 rows | yes: no refund above the issued fare, no decision without an issued ticket |
| 13 projected settlement: KT9YF9's row | fare 77329.50 · MANUAL_REVIEW R-HIGHVALUE · approved 0.00 · awaiting 77329.50 · net 77329.50 | yes: a review is not money moved. SAVER 29GCSP shows 75 %: 3328.99 -> 2496.74 (ROUND_HALF_UP), net 832.25 |
| 14 settlement totals | INR · 6 tickets · gross 150941.48 · approved refunds 64099.73 · net 86841.75 · awaiting review 77329.50 · 1 open review · 1 rejected | yes: 150941.48 - 64099.73 = 86841.75 |
| 15 open reviews | 1 row: KT9YF9, 77329.50 INR, R-HIGHVALUE, cancelled 2026-12-10T03:37:15Z, model `refund-risk-v1` | yes: the one review is listed for a person |

**HITL:** MANUAL_REVIEW goes to the review inbox only (SNS filter `decision: MANUAL_REVIEW`, `day8/template.yaml:287-295`).
It isn't deducted in settlement until a person approves it. The model scored the 4 APPROVEs and held none of them this run.

## 3. Replay (Lab 3)

`python3 day10/capstone/replay.py --run amol-d10-001` (exit 0)

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 items sha `5e84695cd8f3ab34` · tickets 6 sha `7114bc949c6d28d9` · decisions/ 1 object 645 B sha `2ab350aafe85dcf5` | identical: `5e84695cd8f3ab34` · `7114bc949c6d28d9` · 1 object 645 B `2ab350aafe85dcf5` |
| Your replay: events sent | – | 6 (read from `s3://…/archive/`, original deliveries only), tag `rp1210034217` |
| Outcomes of THIS replay in the decider log (all of them) | – | 6/6 `refund.duplicate_skipped` |
| Your reconciliation query: every event ID OK | 6 OK (1 message each) | 6 OK (2 messages each, still 1 decision each) |
| After vs before: verdict | – | **UNCHANGED** (after one 75 s Firehose buffer) |
| `day10/tests/run_tests.py`: determinism | – | **3/3 DETERMINISTIC** |

Also run: `python3 day8/tests/run_tests.py` -> decide 24/24, risk 23/23, decider 35/35 (READY TO DEPLOY).
`python3 day9/scripts/alarms.py` -> 3 alarms, 0 in ALARM.

**The two claims, kept apart:**
- **Replay idempotency** (this run, this state): step 5b finds the stored record for the same `event_id` with the
  same payload sha256, already emitted, so the decider logs `refund.duplicate_skipped` and writes nothing. That's
  why the fingerprint can't move.
- **Fresh-state determinism** (local test): `decide()` is a pure function of the event, the ticket state and the
  pinned reference data, and the model code is pinned, so the same stream gives the same decisions every time.

**What would NOT survive a replay:** a replay after the idempotency record expires. The record's TTL is 90 days
(`day8/template.yaml`, idempotency table, `expires_at`: "the replay horizon"). After that, the event would be decided
again against TODAY's ticket state, rules and model version, not the ones pinned in the original decision. The
archive keeps the event, but a replay outside the horizon is a re-decision, not a no-op.
