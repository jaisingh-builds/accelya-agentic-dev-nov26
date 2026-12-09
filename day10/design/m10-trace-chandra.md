# Labs 1–3 · One ticket, issue to projected settlement

Participant: chandra · Historical run: `chandra-d10-001` · Date: 2026-12-09 UTC

**Latest rerun:** [chandra-d10-002 evidence and log index](m10-trace-chandra-d10-002.md), redeployed in the replacement sandbox. Its portable evidence bundle is `m10-evidence-chandra-d10-002.zip`. The run-001 evidence below is preserved as historical evidence; do not mix account states or event IDs.

**LIVE VERIFIED.** AWS work was explicitly approved after the local-only phase. Booking is SEEDED from shared reference data; settlement is PROJECTED, not remittance-matched. No external payment was made. Presentation, human review and cleanup are separate, unfinished steps.

## Setup and deployment

- Profile `accelya`, region `us-east-1`; sandbox identity verified without persisting credentials or account ids here.
- SAM's managed artifact-bucket stack was CREATE_COMPLETE. Earlier m4/m8 failures occurred while this bootstrap stack was still creating.
- `accelya-m4-chandra`: deployed, CREATE_COMPLETE.
- `accelya-m8-chandra`: deployed, UPDATE_COMPLETE; `refund-risk-v1` endpoint created; deployed CODE_VERSION verified as `4a58ca6`.
- Existing m5 and m10 stacks were already CREATE_COMPLETE and reused. ECR v1 image exists; m5 had 21 input fixture files. No image rebuild was needed.
- m10 workgroup: Athena engine 3, ENABLED, 104857600-byte query cut-off.
- Day 10 does not deploy m9: only the three m8 alarms are expected in this estate.

## Service boundaries (recorded before implementation)

Scripts use the learner's existing principal; no new script role or permissions were added. Workload deployment uses the course SAM templates.

| Hop | Push/pull | Sync/async and bound | Contract | Principal/access | Failure | Correlation |
|---|---|---|---|---|---|---|
| Capstone → S3 raw | Push | Sync SDK with finite timeouts | Nine-column validated CSV | Learner PutObject on m4 raw; GetObject on manifest | Fail local validation; bounded manifest wait; processor async retry/DLQ | Metadata run-batch |
| Capstone → validated copy | Pull/push | Sync after accepted manifest | Validated CSV including flags/source_line | Learner GetObject m4 validated, PutObject m5 validated | Stop on unbalanced/quarantined/wrong-count manifest | Preserve metadata |
| Capstone → ECS | Push/poll | Async RunTask; STOPPED wait ≤15 minutes | Existing Fargate task/network | Learner RunTask, DescribeTasks, PassRole for existing roles | Placement/nonzero exit fails; no blind second task | run-job environment |
| Capstone → model warmup | Push | Given diagnostic process ≤5 minutes | Given four synthetic features | Learner InvokeEndpoint on m8 endpoint | Warmup exit is not scoring proof; verify actual inference.scored | Given diagnostic; refund correlation starts at API |
| Capstone → API → FIFO | Push | HTTP timeout 15 seconds | Draft-04 cancellation v1.0; stable event id | API key from environment only; existing API integration role | Stop on non-200/network error; preserve run manifest | run-PNR header → attribute |
| Replay ← archive | Pull | Paginated finite SDK reads | Gzip JSONL; original body | Learner List/Get on archive | Exact expected set; reject changed/conflicting body | Original run prefix |
| Replay → FIFO | Push | Sync send per unique event | Group=PNR, new deduplication id | Learner SendMessage on source queue | Stop on failure; never purge/delete | run-replay-token-PNR attribute |
| Replay → state/logs | Pull | Bounded outcome polling plus settle intervals | Full canonical table/decision hashes | Learner Scan/Get on tables, List/Get decisions, FilterLogEvents | Require committed/emitted originals and every replay outcome; compare durable state | Exact replay prefix/event-id set |
| Athena → S3 | Pull | Given workgroup/runner; 100 MB cut-off | Archive/decision JSON, curated decimal Parquet | Existing learner/workgroup query access | Expose missing/extra/conflicting identities, missing curated rows and over-refund | Run prefix plus source key/event ids |

## 1. CloudWatch trace

PNR traced: **RW2DUG** · Ticket: **098-7700000186** · Event: `evt-112f53c9a7670a987f173290`.

Commands: `python3 day9/scripts/insights.py trace 30 --run chandra-d10-001` and the same command with `--run chandra-d10-001-RW2DUG`.

| Hop | UTC | Log group | message | correlation_id |
|---|---|---|---|---|
| raw → processor | 15:13:16 | /aws/lambda/accelya-m4-chandra-processor | file.received | chandra-d10-001-batch |
| processor → validated | 15:13:16 | /aws/lambda/accelya-m4-chandra-processor | zone.written | chandra-d10-001-batch |
| processor completion | 15:13:16 | /aws/lambda/accelya-m4-chandra-processor | file.processed | chandra-d10-001-batch |
| enrich → curated | 15:13:43 | /ecs/accelya-m5-chandra-enrich | job.finished | chandra-d10-001-job |
| decider → model | 15:14:22 | /aws/lambda/accelya-m8-chandra-refund-decider | inference.scored | chandra-d10-001-RW2DUG |
| queue → refund decision | 15:14:22 | /aws/lambda/accelya-m8-chandra-refund-decider | refund.decided | chandra-d10-001-RW2DUG |

The full trace returned 52 rows: batch processed, job finished, six refund decisions and five successful model scores. The high-value ticket was routed to review by rules before scoring. ECS task `7c5fd1c653374f8e840d0a0fc953012f` stopped with enrich exit 0.

**Thin boundary:** batch logs are file/job-level, not independently per-ticket. Relate the validated filename/source_line and local run manifest to the PNR; don't claim a per-ticket batch log that does not exist. Identifier-only lineage at these boundaries is a possible production improvement with volume/access trade-offs.

Logging checker v1.3: m4 **3/3**, this m5 task **32/32**, m8 original plus replay **29/29** application lines conformant, **64 total**. Platform START/END/REPORT lines are excluded by the checker.

## 2. Athena reconciliation and projected settlement

All five files in `day10/capstone/sql/` executed successfully via athena10.py with `--run chandra-d10-001`.

| Query | Actual result | QueryExecutionId |
|---|---|---|
| 11_reconcile, before replay | Six expected ids, all OK; one delivery, publication and decision id each | 90d07e5a-4309-412c-b1e0-8e025bbd4865 |
| 12_over_refund | Zero findings | d6c88425-823e-4e46-b017-ffac998367c0 |
| 13_projected_settlement | Six tickets; no missing/duplicate curated rows; five PROJECTED and one OPEN_REVIEW | 2d7f2b27-ef67-455b-93f2-81310830128d |
| 14_settlement_totals | INR gross 104924.48; approved refunds 11328.93; projected net 93595.55; awaiting review 1; unresolved tickets 0 | 5992f334-bd05-4167-a5c7-d426ce433bfa |
| 15_open_reviews | One R-HIGHVALUE: ZX3RX5, ticket 098-7700000191 | fc78fe88-b728-4962-ad10-084d0ed35d56 |
| 11_reconcile, after replay | Same six expected ids, all OK; two deliveries but still one publication/decision id each | efb0be5f-0ca7-4f39-8ff1-2746842a137d |

The returned identities match all six ids in the local run manifest (not just a count). Each suffix below follows `evt-`:

| Event suffix | PNR | Ticket |
|---|---|---|
| 112f53c9a7670a987f173290 | RW2DUG | 098-7700000186 |
| 129346cf8409733d7a8e4769 | 29GCSP | 098-7700000132 |
| 29216158f184981ff6ccc606 | 4QQMH7 | 098-7700000130 |
| 41298038d5071e4c9d77f27c | ZX3RX5 | 098-7700000191 |
| af8538dce669ac01b97c4f47 | K9WFTD | 098-7700000032 |
| fcb82c0a5afe6ebbd918a605 | 5AZGME | 098-7700000193 |

RW2DUG's row: INR fare **2710.50**, approved refund **2032.88**, projected net **677.62**, no open review.

The review notification was observed without deletion, with masked PNR `ZX****`, matching the R-HIGHVALUE event/correlation. A zero-visibility receive may return the same notification repeatedly; its batch length is NOT a count of distinct reviews. Query 15 identifies one distinct review. It still requires a person's decision; observation is not approval.

## 3. Live replay

Command: `python3 day10/capstone/replay.py --run chandra-d10-001`.

Replay prefix: **chandra-d10-001-replay-86bba7dd**. Sent at 15:19:43–44 UTC; successful unchanged verdict at 15:23:00 UTC. Original bodies were preserved, group=PNR, fresh deduplication ids. All six exact event ids were observed as `refund.duplicate_skipped`, not inferred from an aggregate count.

Local proof: `day10/runs/chandra-d10-001-replay-86bba7dd.json` (ignored runtime evidence). These full fingerprints are retained here so the conclusion survives exclusion of runs/ from git:

| Durable state | Before count | After count | SHA-256 before = after |
|---|---|---|---|
| Idempotency table | 6 | 6 | af7207b3386bf63a8030daba2e61d9187dee67d0e39b15108cea62ffbc492013 |
| Ticket table | 6 | 6 | bf82ee86ffbaca233c2995de3b79801cab1ba63f00c4942c220040c1f279129f |
| All decision records | 6 | 6 | 986d68118da170c0b7aa62fa79d6d3abc680475977c2a32ea61794d64a3e5fe6 |

**Verdict: UNCHANGED.** Before/after settling windows were 180 seconds. Query 11 after replay confirms two archived receipts and one published decision per event. The archive intentionally grows on replay and is excluded from unchanged-state claims. SNS/Firehose publication can repeat after a crash; downstream consumers still require decision_id deduplication.

**Separate claims:** this live run demonstrates replay idempotency against existing state; the local golden-stream test demonstrates fresh-state determinism, **3/3 PASS**. Neither claim establishes an unlimited idempotency lifetime beyond the retention policy.

## Final operational checks and remaining work

- After replay: all three m8 alarms OK, zero in ALARM.
- Source events queue: visible 0 / in flight 0. Events DLQ: 0 / 0. Processor DLQ: 0 / 0. No failed-event disposition remains for this run.
- Local capstone tests rerun before execution: **20/20 PASS**. Existing verified Day 8 local suites: decide 24/24, risk 23/23, decider 35/35. On Windows use PYTHONUTF8=1 for child processes.
- No application fix was needed during this live test; all five SQL queries succeeded on Athena engine 3 as written.
- Pending: human resolution of the high-value review, presentation, independent peer review, trainer critique, current IAM/cost review and explicit cleanup approval. No claim of production readiness follows from these happy-path tests.
- No inbox message, queue, stack or working-tree file was deleted. No cleanup, commit or push was performed. Keep the estate running only as long as needed; request cleanup separately.
