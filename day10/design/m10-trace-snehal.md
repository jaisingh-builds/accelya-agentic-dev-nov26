# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `snehal`  ·  Run: `snehal-d10-001`  ·  PNR traced: `373FLL`  ·  Ticket: `098-7700000021`

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 2026-12-09 17:39:23.096 | `/aws/lambda/accelya-m4-snehal-processor` | `file.received` | `snehal-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 2026-12-09 17:39:23.243 | `/aws/lambda/accelya-m4-snehal-processor` | `zone.written` | `snehal-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 2026-12-09 17:39:58.410 | `/ecs/accelya-m5-snehal-enrich` | `job.finished` | `snehal-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 2026-12-09 17:40:35.809 | `/aws/lambda/accelya-m8-snehal-refund-decider` | `refund.decided` (decision=APPROVE, refund_rule_id=R-FLEX, event_id=evt-373FLL-d10) | `snehal-d10-001-373FLL` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 2026-12-09 17:40:35.548 | `/aws/lambda/accelya-m8-snehal-refund-decider` | `inference.scored` (event_id=evt-373FLL-d10) | `snehal-d10-001-373FLL` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | your settlement query's row | – |

Source: `python3 day9/scripts/insights.py trace 1440 --run snehal-d10-001` (52 rows across 3 log groups). For the full
timestamps and hop 4's fields I ran the same Logs Insights query with `@timestamp` untruncated. Hop 5 is logged
261 ms *before* hop 4: the decider scores the event first, then stores and logs the decision. Both lines carry the
same event_id.

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?

The trace is thinnest at hops 1-3. They show that the file `ticket_issue_AI_2026-12-09_snehal-d10-001.csv` (6 PNRs)
was received, validated and curated. They do not show that `373FLL` was in it: none of those lines carry a `pnr` or
`ticket_number`. The job side is even weaker. Under `snehal-d10-001-job` the enrich task logged 22 `file.read` and
8 `partition.written` lines for a run that uploaded one file, so the job id can't single out this file, let alone
this PNR. Today the only link from the PNR back to the batch is in the data, not the logs: the `curated_tickets` row
for `373FLL` (`source_key`, `source_line`) joined to the decision by `pnr`/`ticket_number` in Athena (Lab 2).

*What it would take:* every row in the processor (validate) and the enrich job (curate) would need its own log line,
such as `row.validated` / `row.curated` with `pnr` and `ticket_number`. Both keys are already in
`docs/logging-contract.json`, and they are identifiers, not payload, so the contract allows it. Alternatively, the
correlation id could switch to `<run>-<PNR>` per row.
*Is it worth it:* no, not as per-row logs. A real ticket-issue file has thousands of rows, so log volume, ingestion
cost and Insights scan grow with row count, all to repeat what the curated Parquet already holds. A per-row
correlation id would also break the one-id-per-file view that ops uses for the batch. The cheaper fix is lineage
rather than logging:
keep the batch logs per file, and carry the batch link forward into the per-PNR side. For example, put `source_key`
and `source_line` (or the `<run>-batch` id) into the cancellation and decision records. A PNR could then be traced
from its decision back to its file in one Athena join, with no added log volume.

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
| Before: idempotency / tickets / decisions (your fingerprint) | | |
| Your replay: events sent | – | |
| Outcomes of THIS replay in the decider log (all of them) | – | |
| Your reconciliation query: every event ID OK | | |
| After vs before: verdict | – | |
| `day10/tests/run_tests.py`: determinism | | |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: ___ · fresh-state determinism (local test) holds because: ___

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it):
