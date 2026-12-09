# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `shoaib`  ·  Run: `shoaib-d10-001`  ·  PNR traced: `KRC9ZG`  ·  Ticket: `098-7700000165`

Run on 2026-12-09 against the estate `accelya-m4/m5/m8-shoaib` + `accelya-m10-shoaib`. Code: `day10/capstone/`.
Plan and expectations: `day10/capstone/runs/shoaib-d10-001.json`. Flow result: **6/6 decisions as expected**.

| story | PNR | expected (real `decide()` + model card) | actual (`refund.decided`) |
|---|---|---|---|
| flex | NK4N4M | APPROVE R-FLEX | APPROVE R-FLEX |
| flex2 | Y44BZN | APPROVE R-FLEX | APPROVE R-FLEX |
| saver | FVN9PF | APPROVE R-SAVER | APPROVE R-SAVER |
| business | KRC9ZG | APPROVE R-BUSINESS (scored, auto_approve) | APPROVE R-BUSINESS |
| highvalue | KT9YF9 | MANUAL_REVIEW R-HIGHVALUE (not scored) | MANUAL_REVIEW R-HIGHVALUE |
| noshow | 6G593V | REJECT R-NOSHOW (not scored) | REJECT R-NOSHOW |

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

`python3 day9/scripts/insights.py trace 60 --run shoaib-d10-001` and `... --run shoaib-d10-001-KRC9ZG`.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 17:57:15 | /aws/lambda/accelya-m4-shoaib-processor | `file.received` | `shoaib-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 17:57:15 | /aws/lambda/accelya-m4-shoaib-processor | `zone.written` | `shoaib-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 17:57:43 | /ecs/accelya-m5-shoaib-enrich | `job.finished` | `shoaib-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 17:58:38 | /aws/lambda/accelya-m8-shoaib-refund-decider | `refund.decided` | `shoaib-d10-001-KRC9ZG` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 17:58:38 | /aws/lambda/accelya-m8-shoaib-refund-decider | `inference.scored` | `shoaib-d10-001-KRC9ZG` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | settlement 2026-12-18, fare 40233.25 INR, APPROVE R-BUSINESS, refund 40233.25, projected net 0.00 | – |

The MANUAL_REVIEW to follow: `--run shoaib-d10-001-KT9YF9` gives `batch.archived` 17:58:38 and `refund.decided`
17:58:39 (MANUAL_REVIEW R-HIGHVALUE). No `inference.scored`: a high-value refund never reaches the model.

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`-batch`, `-job`): CloudWatch proves the FILE
was processed and the JOB curated it, not that ticket KRC9ZG did. The join from batch to the ticket today is data,
not logs: the curated row's `source_key` carries the run id, and `event_id = <run>-<PNR>`. To make the batch side
per PNR: log one `record.validated` line per row (pnr, ticket_number, source_line) in the processor and one per
curated row in enrich, or carry a `correlation_id` column through validated/ and curated/. Worth it at low volume
for audits; at production file sizes (100k rows) it multiplies log cost, so the better answer is the column in the
data plus an Athena join, and keep the logs file-level.

## 2. Reconcile and settle (Lab 2)

`python3 day10/scripts/athena10.py day10/capstone/sql/<q>.sql --run shoaib-d10-001`

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, 6 OK; deliveries 1, decisions 1 each | Yes: every archived event_id has exactly one terminal decision, matched by ID; no MISSING/EXTRA/OVERLAP/CONFLICT. All queues and DLQs 0 (`queues.sh`) |
| 12 over-refund (expect 0 rows) | 0 rows | Yes: no approved refund above its fare, no currency mismatch, no decision on an un-curated ticket |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | KRC9ZG 098-7700000165 J: fare 40233.25 INR, APPROVE R-BUSINESS, refund 40233.25, net 0.00, PROJECTED | Yes: BUSINESS refunds 100 %, below the 50 000 INR high-value threshold |
| 14 settlement totals: gross, refunds, net, awaiting review | 2026-12-18 INR: 6 tickets, gross 138202.23, approved refunds 51718.73, net 86483.50, awaiting review 1 (77329.50), rejected 1; net if every review approved 9154.00 | Yes: per currency, DECIMAL; only APPROVE deducted; the review is held, not deducted |
| 15 open reviews | 1: KT9YF9 / 098-7700000162, R-HIGHVALUE, held 77329.50 INR, cancelled 17:57:10Z | Yes: the one MANUAL_REVIEW reaches the list. "Open" because the estate records no reviewer outcome yet (backlog) |

## 3. Replay (Lab 3)

`python3 day10/capstone/replay.py --run shoaib-d10-001 --tag rp1` -> evidence `day10/capstone/runs/shoaib-d10-001-rp1.replay.json`

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idem 6 items `296ce65e37be0835` (all emitted) · tickets 6 `7e4cfc0c89ce4647` · decisions 6 lines / 6 ids `8ab98d9e3461cdf7` | idem `296ce65e37be0835` · tickets `7e4cfc0c89ce4647` · decisions 6 lines `8ab98d9e3461cdf7` |
| Your replay: events sent | – | 6 (from `archive/`, original bodies byte-for-byte, group = PNR, dedup id `<event_id>-rp1`, correlation `shoaib-d10-001-rp1-<PNR>`) |
| Outcomes of THIS replay in the decider log (all of them) | – | 6/6 `refund.duplicate_skipped` (`insights.py trace 30 --run shoaib-d10-001-rp1`) |
| Your reconciliation query: every event ID OK | 6 OK, deliveries 1 | 6 OK, deliveries 2, decisions still 1 |
| After vs before: verdict | – | **UNCHANGED** (all three fingerprints equal, after waiting out the 60 s Firehose buffer) |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC | 3/3 DETERMINISTIC |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: step 5b finds each
event_id in the idempotency table with the same payload sha256 and `emitted = true`, so it logs
`refund.duplicate_skipped` and returns before 5d-5h - no model call, no commit, no emit; the replay sent the
archived body unchanged, so the hash matched (a regenerated body would have been R-CONFLICT) · fresh-state
determinism (local test) holds because: `decide()` and `risk` are pure (no clock, no randomness, pinned rules and
ref data by sha256), money is Decimal ROUND_HALF_UP, and a stored decision is re-emitted, never recomputed - so the
golden stream gives the same sorted decisions fingerprint on two fresh runs and after a full replay.

**What would NOT survive a replay:** the idempotency record has a 90-day TTL ("the recovery replay horizon",
REFERENCE_ARCHITECTURE hop 5 settings). Replay an event older than that and 5b finds nothing: the decider decides
again against the CURRENT ticket state (REFUNDED -> a new REJECT R-DUPREFUND record) and the current model, so
decisions/ changes. The reference architecture deals with it in hop 10: recovery mode is limited to a 90-day window;
anything older, or any wrong decision, goes through **correction mode** - Athena findings become new
`refund_correction` events reviewed under H6 - never a re-drive of old events through the money path.
Also noted: our replay orders by arrival (`sent_timestamp`); the reference job sorts by
`(pnr, cancellation_timestamp, event_id)` - identical here (one event per PNR), but it matters for multi-event PNRs.
