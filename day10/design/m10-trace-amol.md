# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `amol`  ·  Run: `amol-d10-001`  ·  PNR traced: `KT9YF9` (the high-value story)  ·  Ticket: `098-7700000162`

> **Status: code checked in, live run pending.** Every cell marked _pending live run_ is filled from the outputs
> of the commands under it after the estate is deployed (Lab 0). Nothing below is claimed without an output.
> The PNR above is what `capstone_flow.py --dry-run` picked on 2026-12-09; the live run re-picks if a ticket is
> already in the ticket table, so confirm it from the run's first lines.

**Scope, said out loud:** the booking is SEEDED from `day8/src/decider/ref/bookings.json` (no booking events on a
queue), and settlement is PROJECTED (fare issued minus approved refund; no remittance matched). Both are backlog items.

**The run (dry run, local, 2026-12-09):** 6 AI tickets, all valid against the Module 4 rules.

| Story | PNR | Ticket | Fare (INR) | Rules expect |
|---|---|---|---|---|
| flex | JSCXNM | 098-7700000167 | 13132.25 | APPROVE R-FLEX, then scored by the model |
| flex2 | YQXQNR | 098-7700000018 | 4457.25 | APPROVE R-FLEX, then scored |
| saver | 4QQMH7 | 098-7700000130 | 3301.99 | APPROVE R-SAVER (75 %), then scored |
| business | YV5FD8 | 098-7700000073 | 42650.25 | APPROVE R-BUSINESS, then scored (likely R-RISK) |
| highvalue | KT9YF9 | 098-7700000162 | 77329.50 | MANUAL_REVIEW R-HIGHVALUE (not scored) |
| noshow | SLUPQ9 | 098-7700000120 | 6516.00 | REJECT R-NOSHOW (not scored) |

```bash
source day10/scripts/env.sh amol
python3 day10/capstone/capstone_flow.py --run amol-d10-001
```

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

```bash
python3 day9/scripts/insights.py trace 30 --run amol-d10-001           # hops 1-3 (batch, job) and 4-5 for all PNRs
python3 day9/scripts/insights.py trace 30 --run amol-d10-001-KT9YF9    # hop 4 for the traced ticket
```

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | _pending live run_ | m4 processor | `file.received` | `amol-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | _pending live run_ | m4 processor | `zone.written` | `amol-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | _pending live run_ | m5 enrich | `job.finished` | `amol-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | _pending live run_ | m8 decider | `refund.decided` | `amol-d10-001-KT9YF9` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | not scored: R-HIGHVALUE is already a review | – | – | – |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | `13_settlement.sql` row for KT9YF9 | – |

**Where the trace is thinnest:** hops 1-3 carry the file's and the job's id (`-batch`, `-job`), not the PNR, so
"find KT9YF9 in the batch" means joining on the file name. To make it per PNR, the processor and the job would log
one line per record with the PNR's correlation id. With six tickets that's cheap. With 600 tickets per file it's 600
lines per hop and costs more in log ingestion. I'd keep it file-level and use the manifest (`source_key`, `source_line`)
to get from a PNR to its file.

## 2. Reconcile and settle (Lab 2)

```bash
for q in 11_reconcile 12_over_refund 13_settlement 14_settlement_totals 15_open_reviews; do
  python3 day10/scripts/athena10.py day10/capstone/sql/$q.sql --run amol-d10-001; done
bash day9/scripts/queues.sh        # explains any MISSING: DLQ or still in flight
```

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | _pending live run_ | expect 6 rows, all OK |
| 12 over-refund (expect 0 rows) | _pending live run_ | expect 0 rows |
| 13 projected settlement: KT9YF9's row (fare, decision, refund, projected net) | _pending live run_ | expect fare 77329.50, MANUAL_REVIEW, approved 0, awaiting 77329.50, net 77329.50 |
| 14 settlement totals: gross, refunds, net, awaiting review | _pending live run_ | gross = sum of the 6 fares (147387.24) |
| 15 open reviews | _pending live run_ | expect KT9YF9 plus any APPROVE the model held (R-RISK / R-RISKHIGH) |

## 3. Replay (Lab 3)

```bash
python3 day10/capstone/replay.py --run amol-d10-001
python3 day10/tests/run_tests.py
```

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | _pending live run_ | _pending live run_ |
| Your replay: events sent | – | _pending live run_ (expect 6) |
| Outcomes of THIS replay in the decider log (all of them) | – | _pending live run_ (expect 6 × `refund.duplicate_skipped`) |
| Your reconciliation query: every event ID OK | _pending live run_ | _pending live run_ |
| After vs before: verdict | – | _pending live run_ (expect UNCHANGED) |
| `day10/tests/run_tests.py`: determinism | – | **3/3 DETERMINISTIC** (run locally 2026-12-09 against the reviewed decider from `day9/given/day8`; no AWS needed) |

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
