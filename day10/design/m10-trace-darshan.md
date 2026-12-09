# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `darshan`  ·  Run: `darshan-d10-001`  ·  PNR traced: `KT9YF9` (the MANUAL_REVIEW)  ·  Ticket: `098-7700000162`

Estate: AI sandbox `992382779076`, us-east-1 · stacks `accelya-m4/m5/m8/m10-darshan` · decider `code_version=bfbc092`,
model `refund-risk-v1` · flow: `python3 day10/capstone/capstone_flow.py --run darshan-d10-001` (6 tickets, all 6 steps OK,
HTTP 200 × 6) · decisions as expected 6/6 (5 × APPROVE, 1 × MANUAL_REVIEW R-HIGHVALUE).

**Evidence packaged in the branch** (for scoring after the sandbox is gone): `day10/capstone/artifacts/darshan-d10-001/`,
collected live by `python3 day10/capstone/collect_artifacts.py --run darshan-d10-001 --minutes 240`. Each file holds
the exact command and its output; `MANIFEST.json` records every command's exit code (ALL OK, collected 2026-12-09T12:52:59Z).

| Section / checklist row | Artifact |
|---|---|
| Estate and scope (row 1), alarms (row 8) | `01_env.txt`, `02_alarms.txt` |
| §1 trace: run, the review PNR, a scored PNR (row 6) | `03_trace_run.txt` (64 rows = 52 for the run + 12 for its replay), `04_trace_pnr_KT9YF9.txt`, `05_trace_pnr_6MBA97.txt` |
| §2 queries 11-15 (rows 4, 5, 11) | `07_q11_reconcile.txt` … `11_q15_open_reviews.txt` (11 is the after-replay view: received 2, 1 decision) |
| §3 replay (row 2) | `06_trace_replay_111637.txt`, `darshan-d10-001-replay-111637.json` (outcomes + before/after fingerprints) |
| DLQ dispositions (row 7) | `12_queues_dlq.txt` |
| MANUAL_REVIEW reached a person (row 11) | `13_review_inbox.txt`: subscription filter `{"decision":["MANUAL_REVIEW"]}`, 6 published, **1 sent to the review inbox at 10:59 UTC**, read (deleted) once by `inbox.py` |
| Golden + determinism (row 1) | `14_determinism.txt` (3/3), `15_golden_day8.txt` (decide 24/24, risk 23/23, decider 35/35) |
| Logging contract | `16_decider_logs_contract.txt` (decider, last 240 min: CONFORMANT) |
| Inputs of the run | `darshan-d10-001.json` (run record), `ticket_issue_AI_2026-12-09_darshan-d10-001.csv` (synthetic tickets) |

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 11:02:16 | `/aws/lambda/accelya-m4-darshan-processor` | `file.received` | `darshan-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 11:02:16 | `/aws/lambda/accelya-m4-darshan-processor` | `zone.written` (then `file.processed`) | `darshan-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 11:02:50 | `/ecs/accelya-m5-darshan-enrich` | `job.finished` (after `job.started` 11:02:48, 22 × `file.read`, 8 × `partition.written`) | `darshan-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 11:03:36 | `/aws/lambda/accelya-m8-darshan-refund-decider` | `refund.decided` (MANUAL_REVIEW R-HIGHVALUE; after `batch.archived` 11:03:36) | `darshan-d10-001-KT9YF9` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | – | – | **not scored**: R-HIGHVALUE is already a review, the model is only asked for an APPROVE. For contrast, PNR `6MBA97` (APPROVE R-FLEX): `inference.scored` 11:03:34, same log group, `darshan-d10-001-6MBA97` | `darshan-d10-001-KT9YF9` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | `13_settlement`: KT9YF9 fare 77329.50, approved 0.00, open 77329.50, projected_net 77329.50, AWAITING_REVIEW | – |

`insights.py trace 30 --run darshan-d10-001`: 52 rows across the 3 log groups (3 m4, 34 m5, 15 m8) ·
`--run darshan-d10-001-KT9YF9`: 2 rows (`batch.archived`, `refund.decided`) · `--run darshan-d10-001-6MBA97`: 3 rows
(`batch.archived`, `inference.scored`, `refund.decided`).

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?
From CloudWatch alone I can prove the FILE was received, validated and curated, not that ticket `098-7700000162` was:
the m4 and m5 lines carry counts, not rows. Making it per PNR means one log line per row in m4 (`record.routed` with
`pnr`, `ticket_number`, `source_line`) and m5 (`record.curated`), each with a per-ticket correlation id such as
`<run>-batch-<PNR>`. That is identifiers only (contract-safe), but it multiplies log volume by the rows per file
(40-60,000 rows a night for W2): CloudWatch ingest cost and Insights scan time grow with it. Not worth it as a default:
the batch side already has per-row evidence in the data itself (validated/ CSV with `source_line`, the quarantine
sidecars, the manifest), and Lab 2's reconciliation proves per ticket by ID. Worth it only as a sampled or on-error
mode (log a row only when it is quarantined or flagged).

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, **6 OK**: every event_id received once and decided once (5 APPROVE, 1 MANUAL_REVIEW R-HIGHVALUE); 0 MISSING, 0 EXTRA, 0 OVERLAP | Yes: matched by event_id between `archive` and `decisions`, not by count; nothing to explain (`queues.sh`: refund-events.fifo, its DLQ and the m4 DLQ all visible 0, in flight 0) |
| 12 over-refund (expect 0 rows) | **0 rows** | Yes: no refund above its ticket's fare, no currency mismatch, no refund for a ticket the batch didn't issue |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | KT9YF9 `098-7700000162`: fare 77329.50 · MANUAL_REVIEW R-HIGHVALUE · approved 0.00 · **open 77329.50** · projected_net 77329.50 · AWAITING_REVIEW. Other 5: SETTLED_NET (e.g. 6G593V SAVER 75 % of 8289.50 = 6217.13 HALF_UP, net 2072.37) | Yes: the review's refund is NOT deducted until a reviewer decides; FLEX/BUSINESS net 0.00, SAVER keeps 25 % |
| 14 settlement totals: gross, refunds, net, awaiting review | INR · 6 tickets · gross 140328.23 · approved refunds 59801.61 · **projected net 80526.62** · 1 awaiting review · open refunds 77329.50 | Yes: 140328.23 − 59801.61 = 80526.62 to the cent (DECIMAL(12,2), never double) |
| 15 open reviews | 1 row: `evt-KT9YF9-0532cf5a`, KT9YF9, R-HIGHVALUE, open 77329.50, `darshan-d10-001-KT9YF9` | Yes: exactly the one MANUAL_REVIEW of the run; its correlation_id is the trace handle for H1 |

Queries: `day10/capstone/sql/11_reconcile.sql … 15_open_reviews.sql`, run with
`python3 day10/scripts/athena10.py day10/capstone/sql/<file>.sql --run darshan-d10-001` (all SUCCEEDED, ≤ 2.2 KB scanned each).

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency **6** items (sha256 `0244ebae4bf7…`) · tickets **6** (`194cbe19f032…`) · decisions/ **1** object (`8ff92197e7ef…`): sha256 over every item (canonical JSON) / every object (key, ETag, size), sorted | – |
| Your replay: events sent | – | **6** from `s3://$B/archive/` (one per event_id of the run, earlier replays excluded), body byte-for-byte as archived, to `refund-events.fifo`: MessageGroupId = PNR, NEW MessageDeduplicationId `replay-111637-<event_id>`, correlation_id `darshan-d10-001-rpl-111637-<PNR>` |
| Outcomes of THIS replay in the decider log (all of them) | – | **6/6 `refund.duplicate_skipped`**, 0 decided / reemitted / conflict / rejected / dead-lettered (`insights.py trace 30 --run darshan-d10-001-rpl-111637`: 12 rows = 6 × `batch.archived` + 6 × `refund.duplicate_skipped`, 11:16:42-43 UTC). No `inference.scored`: the model wasn't asked again. Judged only after all 6 had an outcome, plus 70 s for Firehose |
| Your reconciliation query: every event ID OK | 11: 6/6 OK, received 1 each | 11: **6/6 OK, received 2, decision_records 1** each: the replay reached the queue and the archive, and still one decision per event_id · 12: 0 rows · 14 unchanged: net 80526.62, 1 awaiting review |
| After vs before: verdict | – | idempotency 6 (`0244ebae4bf7…`), tickets 6 (`194cbe19f032…`), decisions/ 1 (`8ff92197e7ef…`): **identical → UNCHANGED** (`day10/capstone/replay.py`, report `day10/runs/darshan-d10-001-replay-111637.json`) · queues and DLQ: 0 visible, 0 in flight |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC (Lab 0) | **3/3 DETERMINISTIC**: decisions match the expected file, same fingerprint twice and after a replay, one terminal decision per event |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: step 5b reads the
idempotency record by `event_id` (ConsistentRead) and finds it COMPLETED, emitted, with the same `payload_sha256`
(the body is replayed exactly as archived), so the decider skips before decide/commit/emit: nothing is written, and the
fingerprints prove it · fresh-state determinism (local test) holds because: `decide()` is a pure function of the
event, the ticket state and the pinned rules / reference data / model version (no clock, no randomness, money in
Decimal ROUND_HALF_UP), so the same events into an EMPTY state give the same decisions and the same fingerprint every
time. The first claim says "a replay changes nothing here"; the second says "a rebuild from zero gives the same answer".

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it): a replay after the
idempotency items EXPIRE. Their TTL is 90 days (hop 5 settings, "the recovery replay horizon"): replay an older event
and 5b finds nothing, so it is decided again, now against today's ticket state (REFUNDED → R-DUPREFUND or R-STALE)
and possibly today's pins, and a new decision record is emitted. The architecture handles it with the pins on every
decision (§5e: `rules_sha256`, `ref_data_sha256`, `model_version`, `code_version`) and the Module 10 replay job's
`--dry-run` decision-diff (§5a H5): an old event is replayed against fresh state with the ORIGINAL pins into `diffs/`
only, never into the queue, and a human approves before anything is re-sent. A second one: anything outside the
decider's transaction, e.g. the SNS notification already delivered to a reviewer, is not "undone" or "redone" by a
replay; `decision_id = event_id` lets downstream dedup it.
