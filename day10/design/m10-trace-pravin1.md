# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `pravin1`  ·  Run: `pravin1-d10-001`  ·  PNR traced: `WK3DEG`  ·  Ticket: `098-7700000001`

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 2026-12-09 11:00:43 | `/aws/lambda/accelya-m4-pravin1-processor` | `file.received` | `pravin1-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 2026-12-09 11:00:43 | `/aws/lambda/accelya-m4-pravin1-processor` | `zone.written` (validated 6, then `file.processed`) | `pravin1-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 2026-12-09 11:02:24 | `/ecs/accelya-m5-pravin1-enrich` | `job.finished` (after `job.started` 11:02:22) | `pravin1-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 2026-12-09 11:03:13.825 | `/aws/lambda/accelya-m8-pravin1-refund-decider` | `refund.decided` APPROVE R-BUSINESS (after `batch.archived` 11:03:13) | `pravin1-d10-001-WK3DEG` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 2026-12-09 11:03:13.614 | `/aws/lambda/accelya-m8-pravin1-refund-decider` | `inference.scored` auto_approve, model refund-risk-v1 | `pravin1-d10-001-WK3DEG` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | see section 2, query 13 | – |

All six tickets of the run, from the decider log (`refund.decided`):

| PNR | event_id | decision | rule | scored |
|---|---|---|---|---|
| MSUAK4 | pravin1-d10-001-7700000012 | MANUAL_REVIEW | R-HIGHVALUE | no (already a review) |
| WK3DEG | pravin1-d10-001-7700000001 | APPROVE | R-BUSINESS | auto_approve |
| QCJU4K | pravin1-d10-001-7700000003 | APPROVE | R-FLEX | auto_approve |
| 5W77ZV | pravin1-d10-001-7700000005 | APPROVE | R-SAVER | auto_approve |
| V6U2YB | pravin1-d10-001-7700000008 | APPROVE | R-FLEX | auto_approve |
| YQXQNR | pravin1-d10-001-7700000017 | APPROVE | R-BUSINESS | auto_approve |

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?
From CloudWatch alone I can prove the FILE was received, validated (6) and curated, but not that WK3DEG's row was in
it: that link is only in S3 (the CSV, `source_line`). Making it per PNR means the processor and the enrich job log one
line per record (`record.validated` with pnr + ticket_number + source_line): about 6 lines per file here, but
thousands per day at a real BSP file size, which costs log ingestion, for a question the manifest plus
`curated_tickets.source_key/source_line` already answers in Athena. Worth it only for quarantined/flagged records
(the exceptions someone has to chase), not for every validated row.

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, 6 OK; 0 MISSING / EXTRA / OVERLAP. Each event_id: 1 delivery, 1 decision record | Yes: matched by event_id (archive `body.event_id` FULL OUTER JOIN `decisions.event_id`), not by count. Nothing to explain: `queues.sh` shows the events queue, its DLQ and the m4 DLQ all 0 visible / 0 in flight |
| 12 over-refund (expect 0 rows) | 0 rows | Yes: no refund above the fare curated for THIS run's file, no currency mismatch, no decision without an issued ticket |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | WK3DEG 098-7700000001 (D, settles 2026-12-18): fare 44070.00 INR, APPROVE R-BUSINESS, approved refund 44070.00, projected net 0.00. Followed review: MSUAK4 55714.99, MANUAL_REVIEW R-HIGHVALUE, open 55714.99, net 55714.99 | Yes: BUSINESS refunds 100 %, so net 0; SAVER 5W77ZV keeps 25 % (4499.00 - 3374.25 = 1124.75); the review is NOT deducted |
| 14 settlement totals: gross, refunds, net, awaiting review | 2026-12-18 INR: 6 tickets, gross 160265.97, approved refunds 103426.23, projected net 56839.74, 1 review open (55714.99 awaiting), 0 rejected, 0 undecided | Yes: gross - approved = net (160265.97 - 103426.23 = 56839.74) = 1124.75 SAVER residue + 55714.99 held for review |
| 15 open reviews | 1: pravin1-d10-001-7700000012 MSUAK4 R-HIGHVALUE 55714.99 INR, cancelled 2026-12-09T11:03:10Z | Yes: the one high-value fare planted in Lab 1; it moves net by up to 55714.99 when a person decides it |

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 items sha `350b6198d404c6f0` · tickets 6 items sha `8762a3e09d2d3dc3` · decisions/ 1 object sha `2641a85810ea5b6f` (consistent scans; sha256 of sorted items, and of key+ETag+size for S3) | idempotency 6 / `350b6198d404c6f0` · tickets 6 / `8762a3e09d2d3dc3` · decisions/ 1 / `2641a85810ea5b6f` |
| Your replay: events sent | – | 6 events from `s3://$B/archive/` to `refund-events.fifo`: MessageGroupId = PNR, new dedup id `replay-r1-<event_id>`, correlation `pravin1-d10-001-replay-r1-<PNR>` |
| Outcomes of THIS replay in the decider log (all of them) | – | 6 of 6 `refund.duplicate_skipped` (no `refund.decided` / `reemitted` / `conflict`); waited for all 6, then one Firehose buffer (75 s) before "after" |
| Your reconciliation query: every event ID OK | 6 OK, 1 delivery each | 6 OK, 2 deliveries each, still 1 decision record each (no OVERLAP) |
| After vs before: verdict | – | **UNCHANGED**: all three fingerprints identical and every outcome a duplicate skip (`day10/runs/pravin1-d10-001-replay-r1.json`) |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC (Lab 0) | 3/3 DETERMINISTIC |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: the decider checks the
idempotency table by `event_id` + payload sha256 BEFORE any logic (step 5b); the replayed bodies are byte-identical to
the archived ones, the stored record is `emitted`, so it logs `refund.duplicate_skipped` and writes nothing, whatever
the new SQS dedup id. · fresh-state determinism (local test) holds because: the decision is a pure function of the
event, the pinned rules / ref data / code version and the model version: same inputs from an empty state give the same
decisions and the same fingerprint, with no clock, randomness or ordering in the result.

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it):
the idempotency record itself: it has a TTL (`expires_at`, store.py). Replay an event older than the TTL and step 5b
finds nothing, so the decider decides again against TODAY's ticket state, rules and model: the ticket is already
REFUNDED/REVIEW, so it would emit a new R-DUPREFUND / R-DUPPENDING record (an EXTRA decision, an OVERLAP in query 11).
The reference architecture covers it with the archive + pins: a replay beyond the TTL is a rebuild (re-derive from
`archive/` with the decision's pinned rules/ref/code/model versions into a fresh state, then compare), not a re-send
to the live queue. The same goes for a MANUAL_REVIEW a person has since resolved: the live state moved on.
