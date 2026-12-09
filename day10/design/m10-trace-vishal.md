# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `<id>`  ·  Run: `<id>-d10-001`  ·  PNR traced: `<PNR>`  ·  Ticket: `<ticket_number>`

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 2026-12-09 11:33:22 | /aws/lambda/accelya-m4-vishal-processor | `file.received` | `vishal-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 2026-12-09 11:33:22 | /aws/lambda/accelya-m4-vishal-processor | `zone.written` (then `file.processed`: 6 validated, balanced) | `vishal-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 2026-12-09 11:34:03 | /ecs/accelya-m5-vishal-enrich | `job.finished` (after `partition.written`; task exit 0) | `vishal-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 2026-12-09 11:34:48 | /aws/lambda/accelya-m8-vishal-refund-decider | `refund.decided` (APPROVE R-FLEX) | `vishal-d10-001-EQG4Z3` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 2026-12-09 11:34:48 | /aws/lambda/accelya-m8-vishal-refund-decider | `inference.scored` (auto_approve, score 0.0066) | `vishal-d10-001-EQG4Z3` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | `13_settlement`: EQG4Z3 fare 7083.99 - approved 7083.99 (R-FLEX) = net 0.00, FINAL | – |

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?

> Hops 1-3 only prove that the FILE carrying EQG4Z3 was processed: one correlation id covers all 6 tickets. To make them
> per PNR, Module 4 and Module 5 would have to log one line per record (e.g. `record.validated` with pnr + `<run>-<PNR>`),
> which multiplies log volume by the file size and puts PNRs in logs (the logging contract says identifiers and
> counts only). Not worth it at production file sizes. The cheaper link is data, not logs: `source_key` + `source_line`
> in `curated_tickets` ties the ticket back to the file and its `<run>-batch` id (Lab 2).
>
> Other tickets in this run: F6CCJF `098-7700000097` MANUAL_REVIEW R-HIGHVALUE (not scored: already a review);
> GEL975 and CVMQ9S MANUAL_REVIEW R-NOMODEL: `inference.failed` ReadTimeoutError at the 2000 ms model timeout, even
> after `--warm` (the fallback worked as designed: a human decides, no refund is refused); 6G593V APPROVE R-SAVER,
> U9DJL8 APPROVE R-FLEX (both scored auto_approve).

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, 6 OK: each `evt-vishal-d10-001-<PNR>` archived 1, decided 1. 0 MISSING / EXTRA / OVERLAP | Yes: matched on event_id (archive JSON body vs decisions), not on counts. Queues and DLQs (m8 FIFO, m8 DLQ, m4 DLQ) all 0 visible / 0 in flight, so nothing is parked or pending |
| 12 over-refund (expect 0 rows) | 0 rows | Yes: no refund above the issued fare (curated) nor above the fare on the event; every decision has an issued ticket in the same currency |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | EQG4Z3 `098-7700000210` INR fare 7083.99, APPROVE R-FLEX, refund 7083.99, net 0.00, FINAL (settlement_date 2026-12-18) | Yes: FLEX = 100% refund. The MANUAL_REVIEW to follow, F6CCJF: fare 63520.00, R-HIGHVALUE, 63520.00 awaiting review, net 63520.00, OPEN |
| 14 settlement totals: gross, refunds, net, awaiting review | INR: 6 tickets, gross 107054.99, approved refunds 27996.37, net 79058.62; 3 reviews open, 73619.69 awaiting review (3 APPROVE, 0 REJECT) | Yes: gross - approved = net (107054.99 - 27996.37 = 79058.62). Reviews not deducted: worst case net 5438.93 if all three are approved |
| 15 open reviews | 3: F6CCJF R-HIGHVALUE 63520.00 · CVMQ9S R-NOMODEL 4019.25 · GEL975 R-NOMODEL 6080.44 | Partly: R-HIGHVALUE is policy. The two R-NOMODEL are operational (model timeout at 2000 ms): reviews we should not have; backlog item (timeout / provisioned warm capacity) |

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 items sha `2237860bd69f2983` · tickets 6 items sha `44abcf43a5e21178` · decisions/ 1 object sha `17249b68c3beaf4a`, 6 run records sha `1fc076488085ed66` (sha256 of every item / object key+ETag, `replay.py`) | rp2 AFTER: identical on all three (and identical to rp1's BEFORE) |
| Your replay: events sent | – | 6 from `archive/` (bodies byte-for-byte as archived), FIFO group = PNR, new dedup id `rpN-<event_id>`, correlation_id `vishal-d10-001-rpN-<PNR>`. Sent twice: rp1 12:33Z, rp2 12:36Z |
| Outcomes of THIS replay in the decider log (all of them) | – | rp1: 6/6 `refund.duplicate_skipped` · rp2: 6/6 `refund.duplicate_skipped` (all within 20 s; no `refund.decided`, no `inference.scored`, no conflict) |
| Your reconciliation query: every event ID OK | 6 OK, archived 1, decided 1 | 6 OK, archived 3 (original + rp1 + rp2), decided 1: delivered three times, decided once |
| After vs before: verdict | – | UNCHANGED (`replay.py` waits for all 6 outcomes, then 90 s for the Firehose buffer, before the AFTER fingerprint) |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC (Lab 0) | 3/3 DETERMINISTIC |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: the decider's step 5b finds the event_id in the idempotency table with the same payload hash and `emitted=true`, so it returns the STORED decision and writes nothing: no rules, no model call, no commit, no new decision record. It does NOT depend on SQS dedup (we deliberately used new dedup ids) · fresh-state determinism (local test) holds because: `decide()` is pure: the same event + the same pinned rules / ref data / code version gives the same decision, with no clock, randomness or I/O in it (`run_tests.py`, no AWS).

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it):
The idempotency record is not forever: `expires_at` is ~90 days out (DynamoDB TTL). A replay after that is a NEW
decision, taken with whatever rules, ref data and model are deployed then: the two R-NOMODEL tickets (GEL975, CVMQ9S)
could come back APPROVE, and an already-refunded ticket could be decided again. The reference architecture covers it
with the pins on every decision record (rules / ref-data sha, code and model version) plus the decisions/ archive:
the stored decision is the record of truth, and a late replay should be reconciled against it (query 11 would flag
OVERLAP), not trusted to reproduce it.
