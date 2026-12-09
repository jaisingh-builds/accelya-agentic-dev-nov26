# Part B · Peer review against the production-readiness checklist

Reviewer: `akhil` (AI-assisted evidence review) · Reviewed: `darshan`
Their branch: `day10-darshan` · Reviewed commit: `de9a0dd`
Run reviewed: `darshan-d10-001` · Review date: 2026-12-09

## Method and limits

Read the code and committed artifacts at the fixed remote commit above without checking out, modifying or executing
Darshan's workload. No live access to Darshan's sandbox, presentation observation or trainer critique is claimed.
Captured test results are Darshan's committed outputs, not tests rerun by this reviewer against his deployed estate.
An independent local check parsed the committed JSON and Python syntax without executing peer code: the six expected
run event IDs exactly match the six replay outcomes, every outcome is duplicate_skipped, before/after fingerprint
dictionaries are equal, and Decimal arithmetic confirms 140328.23 - 59801.61 = 80526.62.

Paths below refer to **Darshan's reviewed commit**, not similarly named files on Akhil's branch.
`A/` abbreviates `day10/capstone/artifacts/darshan-d10-001/`.
Scoring: 0 missing, 1 partial/claimed, 2 shown with evidence. Artifact-backed workshop readiness is not production sign-off.

| # | Area | Check | Score | Evidence and limitation |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; scope explicit | 2 | `A/14_determinism.txt:1-7` records 3/3; `A/15_golden_day8.txt:1-8` records decide 24/24, risk 23/23, decider 35/35. `day10/reviews/m10-walkthrough-darshan.md:11` explicitly calls booking seeded and settlement projected. These are captured results, not a new live test. |
| 2 | Idempotency | All replay outcomes counted, then state unchanged | 2 | `A/06_trace_replay_111637.txt:1-16` contains six duplicate_skipped lines; `A/darshan-d10-001-replay-111637.json` contains six matching IDs and identical table/object fingerprints before/after. `day10/capstone/replay.py` uses consistent table reads, new FIFO dedup IDs, all-outcome waiting and a 70 s Firehose wait. Decision-object fingerprint covers key/ETag/size, not a separate downloaded-content SHA. This demonstrates this run, not every failure mode. |
| 3 | Ordering | FIFO per PNR; stale event never moves ticket | 1 | `day10/capstone/replay.py` sends `MessageGroupId=pnr`; golden tests are recorded as passing. `day10/reviews/m10-walkthrough-darshan.md:40` concedes no live R-STALE event in this run. `origin/day7-darshan` contains a trail query but no packaged live stale-state before/after output was found in the inspected design/query files. Add exact stale-test/state evidence rather than rely on an uncommitted earlier run claim. |
| 4 | Money | DECIMAL end to end; zero over-refunds; only approved refunds deducted | 1 | `A/08_q12_over_refund.txt:1-5` reports zero rows; `day10/capstone/sql/13_settlement.sql` casts DECIMAL(12,2) and deducts only APPROVE, leaving reviews open. However `day10/capstone/capstone_flow.py:77-85,151-154` computes monetary thresholds/refunds using float without half-up quantization before the threshold comparison. This is the selection/expectation helper, not evidence of an incorrect deployed refund, but it contradicts the end-to-end Decimal claim. See finding F1. |
| 5 | Reconciliation | Every run event ID OK or explained | 2 | `A/07_q11_reconcile.txt:1-11` shows six named IDs, each received=2, decision_records=1, OK; query ID `4bd02a0c-a206-4a00-9d4a-f1ada0d360b7`. Independently matched those expected IDs from `A/darshan-d10-001.json` to the replay report. `sql/11_reconcile.sql` uses a full outer join and distinguishes missing/extra/overlap. Hardening gap: the SQL itself lacks the independent expected-ID set and could miss an event absent from both sources; acknowledged in backlog item 9. |
| 6 | Traceability | One PNR traced using CloudWatch | 2 | `A/03_trace_run.txt` covers m4, m5 and m8 under `darshan-d10-001`; `A/04_trace_pnr_KT9YF9.txt:1-6` shows review-PNR archive/decision; `A/05_trace_pnr_6MBA97.txt:1-7` shows archive/scoring/decision for a scored PNR. `day10/design/m10-trace-darshan.md` explicitly acknowledges batch/job granularity: the PNR-only filter does not show every batch row. |
| 7 | Failure paths | Poison/DLQ trail, model timeout fallback, DLQ dispositions | 1 | `A/12_queues_dlq.txt:1-7` records zero visible/in-flight messages in the events queue and both DLQs. No unresolved messages in that snapshot. `day10/reviews/m10-walkthrough-darshan.md:44` concedes no poison or R-NOMODEL demonstration in this run. An earlier-day query file is not a captured five-attempt plus dlq.observed trail; supply actual failure and recovery outputs. |
| 8 | Observability | Alarms, runbooks and fact-based thresholds | 1 | `A/02_alarms.txt:1-7` records three m8 alarms, zero ALARM. `day8/template.yaml:328-375` defines DLQ, depth and age thresholds, with an H4 runbook description on the DLQ alarm. No Darshan Day 9 remote branch was listed at review time; the m9 dashboard/alarms and threshold rationale are not supplied here. His backlog item 4 identifies this gap. Day 10 not deploying m9 is expected; prior Day 9 evidence is still needed for full credit. |
| 9 | Security | Scoped roles; no payload/PII logging | 1 | `A/16_decider_logs_contract.txt:1-6` reports 29 application lines CONFORMANT. This is a sampled logging check, not a complete estate privacy audit. `day4/template.yaml:58-59` retains AWSLambdaBasicExecutionRole rather than an own-log-group policy; Darshan acknowledges this in backlog item 3. Do not equate the reference queue-policy design with independently verified effective permissions. |
| 10 | Cost | WATCH decisions, retention, cleanup evidence | 1 | The reviewed given m4 template sets 14-day retention; `day10/template.yaml` caps an Athena query at 100 MB, and artifacts show small scans. `day10/reviews/m10-walkthrough-darshan.md:47` claims cleanup, but no captured cleanup output/resource inventory is packaged in A/. Day 9 cost WATCH dispositions are missing (backlog item 4). Neither cleanup nor an empty live estate was independently verified here. |
| 11 | HITL | Review channel reachable; open reviews listed | 2 | `A/13_review_inbox.txt:1-8` records the MANUAL_REVIEW subscription filter, one message sent and one deleted; `A/11_q15_open_reviews.txt:1-6` names KT9YF9 / 098-7700000162 / R-HIGHVALUE, proposed 77329.50. This supports delivery to and consumption from the reviewer channel, not human approval or resolution. Aggregate queue metrics alone do not prove who consumed it; the refund correctly remains open. |
| 12 | AI use | Prompts/output corrections retained; a rejected output explained | 2 | `day10/reviews/m10-walkthrough-darshan.md:55-63` records five rejected/corrected outputs and the checks/replacements; course prompt files are retained in the repository. The concrete example is the correlation-id filter that silently returned no decisions. Earlier Day 7 design is referenced on `day7-darshan`. This is a curated AI-use account, not a complete execution transcript. |

**Total: 18 / 24 · Verdict: ready after fixes (workshop capstone), not production-ready.**

Six rows score 2 (1, 2, 5, 6, 11, 12); six score 1 (3, 4, 7, 8, 9, 10).
This differs from the participant's self-score because the money helper is not Decimal end to end.

## The three most important fixes (for Darshan's backlog)

1. **F1 — make monetary selection and expected outcomes use the same Decimal/half-up policy as the decider.**
   Replace float fare/threshold arithmetic in `capstone_flow.py:77-85,151-154`, quantize to cents before threshold
   classification, then convert to float only where the model feature contract requires it. Add threshold and
   half-up boundary tests. Independent illustrative check (not an actual fare from this run):
   `float('66666.66') * 75 / 100 = 49999.995`, so the current helper tests below 50000, whereas
   `(Decimal('66666.66') * Decimal('75') / 100).quantize(Decimal('0.01'), ROUND_HALF_UP) = 50000.00`, a high-value review.
   Captured refunds/totals remain correct; do not claim this example proves a live over-refund.
2. **F2 — close the security and operations gaps with deployable changes and outputs.** Replace the processor's
   managed basic-execution logging policy with scoped CreateLogStream/PutLogEvents on its own log group; prove a
   new stream works. Supply the missing Day 9 alarm/runbook/threshold and cost WATCH decisions. Package cleanup
   output plus the final resource check before asserting nothing is left running.
3. **F3 — strengthen reconciliation and failure proof beyond the happy path.** Feed the expected event-ID set from
   the run record into reconciliation, so a cancellation missing from both archive and decisions is visible.
   Keep identical re-emissions distinct from conflicting outcomes, but add tests for missing-both, conflicting
   decision copies and same-ID changed payload. Package a stale-event state check, poison-to-DLQ/observation trail,
   timeout fallback and recovery/disposition evidence. These may be prior-day evidence if pinned and inspectable;
   do not inject faults during the presentation just to fill the checklist.

## One thing Darshan did better than my submission

The committed `day10/capstone/artifacts/darshan-d10-001/` package is stronger for offline review than my trace note
plus git-ignored local run files: it preserves exact commands, outputs, query IDs, test results and the replay report.
The collector's `MANIFEST.json` makes command failures visible. ALL OK exit codes are useful provenance, but do not
replace semantic checks (the Decimal helper issue illustrates why code review still matters).

## Items not claimed by this review

- No live peer presentation was observed or scored for delivery quality.
- No trainer feedback is invented or attributed.
- No edits, fault injection, message consumption, cleanup or deployments were performed in Darshan's estate.
- No finding above has been fixed on his branch by this review.
- Akhil's own post-critique backlog and presentation completion still require actual participant/trainer input.
