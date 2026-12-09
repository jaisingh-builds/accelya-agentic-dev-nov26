# Day 10 · Self-review

Participant: Chandra · Branch: `day10-chandra` · Evidence date: 2026-12-09 UTC

Reviewed run: **chandra-d10-002**. This assistant-assisted self-assessment replaces the earlier local-only/run-001 assessment. It is prepared for participant confirmation and trainer assessment, not an independent peer review. Day 10 files remain uncommitted; deployed decider CODE_VERSION is 4a58ca6, not a commit of the new scripts.

## My assessment

My capstone demonstrates the six-ticket integration flow, identity-based reconciliation and duplicate-safe live replay. The evidence supports the assignment's implemented scope: seeded bookings and projected settlement. It does not establish actual payment/remittance processing or production readiness.

The strongest result is that every expected replay event had an observed outcome and the full durable-state hashes remained unchanged. I have kept the incomplete business-review workflow, failure-drill, IAM, cost and independent-assessment evidence visible rather than treating successful deployment as complete assurance.

## Evidence references

- Technical summary: `day10/design/m10-trace-chandra-d10-002.md`.
- Portable evidence: `day10/design/m10-evidence-chandra-d10-002.zip`.
- Logs below: `day10/runs/chandra-d10-002-evidence/` (also included in the ZIP).
- Source: `day10/capstone/`; SQL: `day10/capstone/sql/`.

## Course readiness checklist

Provisional self-scores: 0 missing, 1 partial, 2 shown with evidence. These scores are not trainer approval. Conservative scoring distinguishes implemented controls from unperformed exercises.

| # | Area | Score | Evidence and remaining limitation |
|---|---|---|---|
| 1 | Correctness and scope | 2 | 06-local-tests.log: 20 capstone tests, decide 24/24, risk 23/23, decider 35/35, determinism 3/3. 08/09 logs show six live decisions and five model scores. Seeded/projected scope is explicit; presentation delivery remains unrecorded. |
| 2 | Idempotency | 2 | 12-live-replay.log and replay proof: six exact duplicate-skipped outcomes; full idempotency, ticket and decision hashes/counts unchanged. 14-post-replay.log independently reconciles two receipts and one publication per event. |
| 3 | Ordering | 1 | 10-powertools-messaging-model.log confirms FIFO/redrive configuration; source uses PNR grouping and golden tests cover stale handling. No new live stale-event/redrive ordering drill was performed. |
| 4 | Money | 2 | Existing money tests pass; decimal SQL; query 12 returns zero findings. Query 14 deducts approved refunds only and separates currency. No external payment was made. |
| 5 | Reconciliation | 2 | 11-athena-all-queries.log: all six exact expected event IDs OK, no missing/duplicate curated tickets. 14-post-replay.log repeats reconciliation successfully. |
| 6 | Traceability | 1 | 09-traces-and-operations.log traces RW2DUG at 17:38:12 UTC. Batch logs are file/job-level: source_key/source_line and the run manifest are needed to connect the ticket. This does not fully satisfy a strict CloudWatch-only per-ticket boundary trace. |
| 7 | Failure paths | 1 | Offline tests reject invalid manifests/tasks and missing/changed replay events. Current DLQs are empty, but no fresh poison-to-DLQ or model-timeout drill was performed. Empty queues alone do not prove those paths. |
| 8 | Observability | 1 | Powertools layer, structured correlated logs, 64 conformant sampled lines and three healthy m8 alarms are evidenced. Current alarm-firing/runbook drills and full Day 9 threshold evidence are not established by this run. |
| 9 | Security | 1 | Masked review notification, environment-only API key handling and identifier-only application logs. Capture excludes credential configuration and redacts recognized sensitive fields. Full deployed IAM/retention/access review and credential-rotation confirmation remain outside the evidence. |
| 10 | Cost | 0 | No complete current WATCH/cost assessment or cleanup evidence. Estate was deliberately left deployed pending explicit approval; I do not claim it is stopped. |
| 11 | HITL | 1 | SNS subscription and delivery to the review inbox verified; query 15 lists one R-HIGHVALUE case. Observation is not a person's acceptance or business disposition; no approval workflow is implemented. |
| 12 | AI use | 1 | Assistant involvement and corrections disclosed. Participant clarified the submission process. A personal rejection/amendment of an actual take-home architecture finding still needs confirmation; assistant self-correction is not substituted for that judgement. |
| | **Total** | **15/24** | **Technical lab evidence demonstrated; broader readiness evidence incomplete.** |

Traceability is deliberately scored 1 rather than the earlier provisional 2 because the batch linkage depends on manifest/source evidence outside the PNR-specific CloudWatch messages. This is a correction to the assessment, not a new regression.

## Results I can explain to the trainer

- Six issued tickets and six decisions; five successful model scores; one rules-based high-value hold.
- INR gross 104924.48, approved refunds 11328.93, projected net 93595.55.
- Zero over-refund findings; all six expected identities accounted for before and after replay.
- Six records in each checked durable set before and after replay, with identical full hashes.
- Three alarms OK; source queue and both DLQs empty at the recorded check.
- One open R-HIGHVALUE case: ZX3RX5 / 098-7700000191. It is not approved or paid.

## Highest-priority improvements

1. Add authenticated, audited and idempotent human-review resolution, with a named business owner and explicit uncertainty handling before any actual payment.
2. Implement payment/remittance reconciliation and booking-event integration; retain the current seeded/projected labels until those boundaries are real.
3. Close the verification gaps: live failure/recovery drills, stronger identifier-only lineage, deployed IAM/cost assessment and explicit cleanup disposition. Scale-test the replay verifier before production volume; full-table/full-prefix fingerprints currently materialize data in memory.

## AI reflection and submission boundary

AI helped implement, test and document the assignment. Testing exposed an invalid initial fare-class selection, which the assistant corrected by validating candidates first. The participant separately amended the assistant's submission-process advice: trainer feedback follows submission for assessment, rather than being invented beforehand. These are distinct observations.

The individual take-home still requires the participant to paste the actual prompt and identify an architecture finding they personally rejected, with a reason. This document does not manufacture that decision.

**Conclusion:** ready to present as the recorded assignment implementation for trainer assessment, with gaps declared; not a production approval or a claim that all course human/cleanup activities are complete.

Participant confirmation/date: ____________________

Trainer feedback: awaiting assessment.
