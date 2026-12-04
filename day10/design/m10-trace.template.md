# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `<id>`  ·  Run: `<id>-d10-001`  ·  PNR traced: `<PNR>`  ·  Ticket: `<ticket_number>`

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | | | `file.received` | `<run>-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | | | `zone.written` | `<run>-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | | | `job.finished` | `<run>-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | | | `refund.decided` | `<run>-<PNR>` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | | | `inference.scored` | `<run>-<PNR>` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | `13_settlement_adjustment` row | – |

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | | |
| 12 over-refund (expect 0 rows) | | |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | | |
| 14 settlement totals: gross, refunds, net, awaiting review | | |
| 15 open reviews | | |

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| `snapshot.py`: idempotency / tickets / decisions sha256 (first 16) | | |
| `replay.py`: events replayed | – | |
| `snapshot.py --replay rp<id> --expect 6`: outcomes of THIS replay | – | |
| `11_reconcile.sql`: rows OK | | |
| `snapshot.py --compare`: verdict | – | |
| `day10/tests/run_tests.py`: determinism | | |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: ___ · fresh-state determinism (local test) holds because: ___

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it):
