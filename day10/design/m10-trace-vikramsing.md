# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `vikramsing`  ·  Run: `vikramsing-d10-001`  ·  PNR traced: `NY6YZF`  ·  Ticket: `098-7700000019`

Scope, said out loud: the booking is SEEDED from the reference data both sides share (`day8/src/decider/ref/bookings.json`, no booking events
on a queue) and settlement is PROJECTED (fare issued minus approved refund, before any remittance is matched). Everything between is real.
Code: `day10/capstone/capstone_flow.py`, `sql/11-15`, `replay.py`. Raw evidence: `day10/capstone/runs/vikramsing-d10-001.json` and `.replay.json`.

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Times are UTC, 2026-12-10, copied from `python3 day9/scripts/insights.py trace 30 --run vikramsing-d10-001`
(hops 1-3) and `--run vikramsing-d10-001-NY6YZF` (hops 4-5).

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 03:24:50 | `/aws/lambda/accelya-m4-vikramsing-processor` | `file.received` | `vikramsing-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 03:24:50 | `/aws/lambda/accelya-m4-vikramsing-processor` | `zone.written` | `vikramsing-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 03:25:23 | `/ecs/accelya-m5-vikramsing-enrich` | `job.finished` | `vikramsing-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 03:26:01 | `/aws/lambda/accelya-m8-vikramsing-refund-decider` | `refund.decided` | `vikramsing-d10-001-NY6YZF` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (an APPROVE) | 03:26:01 | `/aws/lambda/accelya-m8-vikramsing-refund-decider` | `inference.scored` | `vikramsing-d10-001-NY6YZF` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | query 13, row `NY6YZF`: fare 5266.50, APPROVE R-SAVER, refund 3949.88, net 1316.62 | – |

(`batch.archived` at 03:26:00 is step 5a for this PNR: the raw event was archived before any logic.)

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`<run>-batch`, `<run>-job`), hops 4-5 are per PNR. What would it take to
make the batch side per PNR too, and is it worth it?
Module 4 and Module 5 would have to log a `pnr` and `ticket_number` on every row (both are allowed keys in the logging contract) and the
batch correlation id would need a per-ticket suffix. It is not worth it at file volume: one line per row multiplies the log volume by the
row count for the sake of a join that already exists in data. `curated_tickets` carries `source_key` and `source_line`, and the Module 4
manifest carries the file's `correlation_id`, so one Athena query links a ticket to its `<run>-batch` and `<run>-job` ids without any per-row logging.
A per-PNR id on the batch side is worth adding only if a poison ROW (not file) ever needs a log-only investigation.

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, all `OK`: `evt-4JXGZX-01`, `evt-AFSFK3-01`, `evt-C8WD2F-01`, `evt-HTQC3C-01`, `evt-MSUAK4-01`, `evt-NY6YZF-01`; 1 decision each. No MISSING, EXTRA or OVERLAP. | Yes. Matched by event ID, not by count. The queues are empty too (`bash day9/scripts/queues.sh`: events, events DLQ and batch DLQ all visible 0, in flight 0). |
| 12 over-refund (expect 0 rows) | 0 rows (`SUCCEEDED rows=0`) | Yes. No approved refund is above its issued fare, and none refers to a ticket that was not issued (the LEFT JOIN would show it). |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | `NY6YZF`: fare 5266.50, APPROVE `R-SAVER`, refund approved 3949.88, open 0.00, projected net 1316.62 | Yes. R-SAVER is 75 %: 5266.50 x 0.75 = 3949.875, rounded HALF_UP to 3949.88; 5266.50 - 3949.88 = 1316.62. Decimal end to end, no `double`. |
| 14 settlement totals: gross, refunds, net, awaiting review | 6 tickets; gross 115312.74; refunds approved 27715.57; projected net 87597.17; awaiting review 1 (open refund amount 84341.99) | Yes. 115312.74 - 27715.57 = 87597.17. The held MANUAL_REVIEW refund is not deducted, so the net still includes that ticket's full fare. |
| 15 open reviews | 1 row: `evt-C8WD2F-01`, PNR `C8WD2F`, `R-HIGHVALUE`, 84341.99 | Yes. The one high-value fare (BUSINESS class J, over the 50000.00 INR threshold) waits for a person instead of being refunded automatically. |

## 3. Replay (Lab 3)

Replay run: correlation_id `vikramsing-d10-001-replay-20261210032859`, 6 events from `s3://$B/archive/`, `MessageGroupId` = PNR,
a new `MessageDeduplicationId` (`replay-<stamp>-<event_id>`).

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 rows `0d3a6755308d753b` · tickets 6 rows `b7d2ff9c23cb8b90` · decisions 6 records `93acc94e92c90088` (count, sha256 prefix) | idempotency 6 `0d3a6755308d753b` · tickets 6 `b7d2ff9c23cb8b90` · decisions 6 `93acc94e92c90088`: identical |
| Your replay: events sent | – | 6 |
| Outcomes of THIS replay in the decider log (all of them) | – | 6 of 6 events have an outcome: 6 x `refund.duplicate_skipped`, nothing else (no `refund.decided`, `refund.reemitted`, `refund.conflict` or retry) |
| Your reconciliation query: every event ID OK | 6 / 6 OK, `received` = 1 | 6 / 6 OK, `received` = 2 (the archive grew by the replay), `decisions` = 1 |
| After vs before: verdict | – | **REPLAY IDEMPOTENT**: state unchanged, 6/6 `refund.duplicate_skipped` |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC | 3/3 DETERMINISTIC |

I waited for ALL replayed events to have an outcome (6/6) and then 75 s for the Firehose buffer to flush `decisions/` before the second
fingerprint, so a decision emitted late would have shown up.

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: step 5b finds the event ID in the idempotency table with the
same payload hash and `emitted = true`, so it logs `refund.duplicate_skipped` and returns before the ticket is loaded, decided, committed or emitted
again · fresh-state determinism (local test) holds because: `decide()` is a pure function (no clock, no AWS, no randomness), so the same events and the
same pinned rules give the same decisions and the same sha256 every time, which `day10/tests/run_tests.py` asserts (3/3).

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it): a replay into a state that has lost its
idempotency rows, for example after the 90-day TTL on idempotency items (the recovery replay horizon) or into a fresh table. The decider would
then decide again with the CURRENT rules, thresholds and model, and the model call can time out and flip a decision to `R-NOMODEL`. The reference
architecture handles this in section 10 ("Recomputing a decision on retry": store once, replay the stored decision) and with the `pins` in each
decision record (rules, reference data, code and model version), plus the H5 decision-diff report (the replay job in `--dry-run`) before any pin changes.
