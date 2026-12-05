# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `suhita`  ·  Run: `suhita-d10-001`  ·  PNR traced: `BBCJCE`  ·  Ticket: `098-7700000114`

Estate: sandbox account of profile `accelya-d7`, us-east-1; stacks `accelya-m4-suhita`, `-m5-`, `-m8-` (ModelVersion `none`, no
SageMaker endpoint: the sandbox user cannot `sagemaker:CreateModel`), `-m10-` (Glue tables + Athena workgroup).
Code: `day10/capstone/capstone_flow.py`, `sql/11..15`, `replay.py`. Run date 2026-12-05.

**Scope, said out loud.** The booking is SEEDED from `day8/src/decider/ref/bookings.json` (no booking events on a queue).
Settlement is PROJECTED: fare issued minus approved refund, before any remittance is matched. Everything between is real.
**One more limit that is mine, not the course's:** there is no model endpoint, so no ticket in this run was scored. The five
APPROVEs that would have been scored became `R-NOMODEL` (held for a person). `R-HIGHVALUE` never reaches the model anyway.

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

Commands: `python3 day9/scripts/insights.py trace 30 --run suhita-d10-001` (file and job hops, and every PNR's decision) and
`... --run suhita-d10-001-BBCJCE` (one ticket). Times are UTC, from the Logs Insights output.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 11:48:08 | `/aws/lambda/accelya-m4-suhita-processor` | `file.received` | `suhita-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 11:48:08 | `/aws/lambda/accelya-m4-suhita-processor` | `zone.written` (then `file.processed`) | `suhita-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 11:48:41 | `/ecs/accelya-m5-suhita-enrich` | `job.finished` (after `partition.written` x8) | `suhita-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 11:49:10 | `/aws/lambda/accelya-m8-suhita-refund-decider` | `refund.decided` | `suhita-d10-001-BBCJCE` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | not applicable for this PNR | – | none: `R-HIGHVALUE` is `MANUAL_REVIEW` before the model step. The other 5 PNRs log `inference.failed` (`error_type=ModelNotDeployed`) at 11:49:10-13 and become `R-NOMODEL` | `suhita-d10-001-<PNR>` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | query 13, row `BBCJCE`: `MANUAL_REVIEW` / `R-HIGHVALUE`, approved refund 0.00, awaiting review 79923.25, projected net 79923.25 (= the fare) | – |

The single-PNR trace returns two lines (`batch.archived`, `refund.decided`): the decider is the only hop that carries the
per-PNR id. The batch hops are only reachable through the run prefix.

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?

An S3 upload carries ONE `correlation-id` in its metadata, so the file is the unit. The enrich job is not even per file:
it rebuilds the curated dataset from everything under `validated/` on each run (it logged 22 `file.read` lines, more than my
one file), so its id is a job id. To trace a ticket there, the processor would log each row's `pnr` (identifiers are
allowed in logs; fares and names are not) with a per-row id such as `<run>-<PNR>`, and the job would do the same per
curated row: roughly one extra log line per row at each hop, which for a large daily file is a lot of log volume and cost.
My view: worth it for the exceptions only (a quarantined or flagged row logs its PNR, which is what a disputed ticket
needs), not for every accepted row, where Athena on `curated_tickets.source_key` already says which file a ticket came from.

## 2. Reconcile and settle (Lab 2)

All commands: `python3 day10/scripts/athena10.py day10/capstone/sql/<file>.sql --run suhita-d10-001`.

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses | 6 rows, all `OK`, 1 decision each. None MISSING / EXTRA / OVERLAP. Run again after both replays: still 6 `OK`, 1 decision each | Yes. Matched by event ID (`evt-suhita-d10-001-<PNR>`) from the archive against the decisions, never by count. Replays carry `suhita-d10-001-replay-<PNR>` and are excluded from the sent side, so a replay that wrongly emitted a decision would show as OVERLAP |
| 12 over-refund (expect 0 rows) | 0 rows (`SUCCEEDED`) | Yes. A decision with no curated ticket would also appear (LEFT JOIN, fare empty): none did |
| 13 projected settlement: your PNR's row | `BBCJCE`, `098-7700000114`, INR, fare 79923.25, `MANUAL_REVIEW` `R-HIGHVALUE`, approved refund 0.00, awaiting review 79923.25, projected net 79923.25 | Yes. Above the 50000.00 INR threshold, so a person decides; nothing is subtracted until then |
| 14 settlement totals | INR, 6 tickets: gross 118444.74, approved refunds 0.00, projected net 118444.74, awaiting review 114570.68, open reviews 6 | Checked by hand: the six fares add to 118444.74 and the six held refunds to 114570.68. Net equals gross only because nothing is APPROVED in this estate (no model). With a model, the modest tickets would normally auto-approve and net would fall |
| 15 open reviews | 6: 1 x `R-HIGHVALUE` (79923.25), 5 x `R-NOMODEL` (3374.25, 4032.74, 8330.00, 4215.19, 14695.25) | Correct behaviour, not a healthy mix: 5 of 6 held for want of a model is the fallback working, not normal operation |

Money check on three SAVER refunds (75 %, `ROUND_HALF_UP`): 4499.00 x 0.75 = 3374.25; 5376.99 x 0.75 = 4032.7425 -> 4032.74;
5620.25 x 0.75 = 4215.1875 -> 4215.19. All match the decision records. Money is `DECIMAL(12,2)` in every query.

## 3. Replay (Lab 3)

`python3 day10/capstone/replay.py --run suhita-d10-001` (fingerprint, send, wait for ALL outcomes, fingerprint, compare).

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 items `4703667817aede55`; tickets 6 items `138570428ead8012`; decision records 6, ids hash `2c32d021be240d41` | identical in all six values |
| Your replay: events sent | – | 6 (one per original event; MessageGroupId = PNR, new MessageDeduplicationId, correlation `suhita-d10-001-replay-<PNR>`) |
| Outcomes of THIS replay in the decider log (all of them) | – | `refund.duplicate_skipped` 6 of 6; nothing else (`batch.archived` x6 is step 5a, the archive write, not an outcome) |
| Your reconciliation query: every event ID OK | 6 `OK` | 6 `OK` |
| After vs before: verdict | – | `IDEMPOTENT: every replayed event skipped, nothing downstream changed` (script exit 0) |
| `day10/tests/run_tests.py`: determinism | 3/3 (before the flow) | 3/3 -> `DETERMINISTIC` (rerun after the replays) |

I ran the replay twice. The first run printed `NOT PROVEN` although its numbers were right: **my own verdict code** counted
`batch.archived` as an unexpected outcome, and could stop waiting before the duplicates had arrived. I fixed `replay.py`
and ran it again from the same state. The decider log therefore shows `refund.duplicate_skipped` 12 times in 30 minutes
(two replays of 6); both left the fingerprint unchanged.

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: step 5b of the decider keys on
`event_id` plus a hash of the payload, and the replay sends the identical body, so every event is `refund.duplicate_skipped`
and nothing is emitted or written (6 idempotency items, 6 ticket items, 6 decision records before and after) ·
fresh-state determinism (local test) holds because: `decide()` is a pure function of the event, the booking and the pinned
rules and reference data (no clock, no randomness), so the fixed golden events give the same decisions, one terminal
decision per event, twice in a row and after a replay.

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it): a replay after the
idempotency record has expired. `day8/template.yaml` puts a 90-day TTL on the idempotency table ("the replay horizon"), so
an event replayed after 90 days would be decided again from scratch, against ticket state that may have moved on. The
90-day horizon is the reference design's answer; the archive keeps the events, but it cannot make a replay safe past that
date. (Related, weaker: CloudWatch Logs retention is 7 days in the labs, 30 in production, so the log proof of a replay's
outcomes expires long before the idempotency state does.)
