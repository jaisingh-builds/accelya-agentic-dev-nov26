# Part B · Improvement backlog

Participant: `akhil` · Branch: `day10-akhil` · Assessed run: `akhil-d10-002`

Submission is assessed through GitHub, as confirmed by the participant. No live presentation is claimed.
Incoming peer review is now supplied: Darshan reviewed Akhil's commit `b1142c5` and run `akhil-d10-002`,
scoring **18/24, ready after fixes**. The review is pinned at commit `529fa3e` on `day10-darshan`, path
`day10/reviews/m10-review-of-akhil.md`. Darshan independently ran the four helper tests; other scores use branch
code and recorded evidence, not live access to Akhil's sandbox.

No trainer critique has been supplied. Sources below distinguish scope, self-review and Darshan's actual incoming
feedback. Reviewing Darshan is a separate activity and is not treated as feedback from him.
Effort S/M/L is relative scope, not a completion-time estimate. The original deferrals are preserved below for audit;
the remediation record that follows supersedes them. Broader production roadmap work is not automatically complete.

## Remediation record after peer feedback

Evidence directory: `day10/capstone/artifacts/akhil-d10-002/` (commands, outputs, capture times and SHA256 manifest).

| Finding | Current disposition | Verification / limits |
|---|---|---|
| D1 / item 13 | Evidence packaged; AI excerpt retained | Sanitized trace, SQL, test, queue, alarm and replay outputs; `23_ai_excerpt.txt` contains selected authentic session excerpts, not a complete transcript. `verify_artifacts.py` checks artifact/source hashes and redaction guards. Recollected historical output is labelled, not presented as a new business run. |
| D2 / item 12 | SQL fixed and regression-tested | One ticket row; identical primary emissions deduplicated; ancillary conflicts excluded from financial effects; conflicting primary copies fail closed as DATA_ERROR. Prior approved refunds survive duplicate rejections; non-advancing rules cannot replace review state. Eleven Athena fixture tests cover multiple decisions, resolved reviews, stale events, ties, missing decisions, invalid amounts and currencies. The original six-ticket totals are unchanged, with zero data_errors. Fixture R-REVIEWED events test analytics only, not a new live correction API. |
| D3a | Live poison trail added; timeout/stale behavior tested with fakes | `24_live_failure_probe.txt`: five actual attempts for the same message ID, BookingNotFound, then a matching SQS DLQ observation at 14:17:18 UTC on 2026-12-09. `13_simulated_failure_tests.txt` records named handler tests for timeout -> R-NOMODEL and stale-state preservation. These are simulated tests, not a live model outage. No production fault configuration was changed. |
| D3b | Reviewer-channel delivery demonstrated | `21_review_channel.txt`: matching high-value notification observed with masked PNR, exact event/correlation IDs and SNS filter. VisibilityTimeout=0, no deletion; receive counters may increase and repeated samples are deduplicated by SQS message ID. This proves channel delivery, not human resolution. |
| D3c | Logging check and focused batch IAM fix completed | `19_live_logging_contract.txt`: 29 original-run/replay lines CONFORMANT. `day9/given/day4/template.yaml` now grants only own-group CreateLogStream/PutLogEvents, deployed via SAM. `22_live_permission_audit.txt` and `25_batch_logging_hardening.txt` verify no managed policy on m4, queue-scoped API role and four post-update log streams. This is not a full effective-permissions audit of every estate role. |
| D3d | Authorized cleanup completed and independently verified | Participant explicitly approved deletion after evidence was pushed in `1aac8ca`. Ran `bash day10/scripts/cleanup_day10.sh akhil` in the verified sandbox, profile `accelya`, region `us-east-1`, on 2026-12-09. All checked owned m4/m5/m8/m9/m10 resources are absent; m9 was never deployed. The synthetic DLQ message was deleted with its queue. Before/after inventories, sanitized cleanup logs and checksums are in `day10/capstone/artifacts/cleanup-akhil/`. Local working copies and GitHub evidence were preserved. |

The take-home assessment is in `day10/takehome/readiness-akhil.md`, explicitly AI-assisted and requiring participant review.
Human resolution, live endpoint-outage testing, full production IAM review, seeded booking replacement and actual remittance
matching remain roadmap work. Neither the peer's historical score nor trainer feedback has been invented or rescored.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Replace seeded bookings with versioned booking events on a queue, connecting the booking/PNR lifecycle to ticket issue. Specify ordering, replay and ownership at each boundary. | Scope: day10/LABS.md:7-10; self | Integration | L | Yes, before claiming booking-to-settlement coverage |
| 2 | Match remittance to the capstone tickets and add reconciliation/dispute handling. Replace projected settlement with evidence of actual matched settlement; keep unresolved reviews separate. | Scope: day10/LABS.md:7-10; trace note section 2; self | Money | M | Yes, before claiming cash settlement |
| 3 | Scope the batch processor's logging permissions to its own log group instead of AWSLambdaBasicExecutionRole; audit effective permissions for the API, queue senders, replay caller and task roles. Demonstrate a new log stream after the fix. | Self: reviewed estate source day9/given/day4/template.yaml:58-59; no complete effective-IAM audit is claimed | Security | M | Yes |
| 4 | Establish workload SLOs and on-call routing for the complete estate: batch failures/dropped events, failed enrichment tasks, model fallback rate, decider errors, queue age and DLQ depth. Carry forward and validate the Day 9 alarms/runbooks; do not rely on today's three queue alarms as complete coverage. | Self: Day 10 rehearsal showed three m8 alarms; Day 9 work exists on day9-akhil, but m9 was not deployed by Day 10 | Observability | M | Yes |
| 5 | Preserve a sanitized, machine-readable evidence package in GitHub: query outputs and IDs, selected identifier-only trace lines, test outputs and replay fingerprints. Give artifacts collection times, source/deployed code versions and checksums; exclude credentials and producer contact fields. | Self: trace note contains recorded results but day10/runs is git-ignored; comparison with Darshan's committed artifact package in m10-review-of-darshan.md | Auditability / submission | S | Yes, for durable review independent of sandbox lifetime |
| 6 | Strengthen replay verification: use consistent DynamoDB reads and an isolated or explicitly quiescent test estate; collect every terminal outcome, reject mixed unexpected outcomes, and compare fresh fingerprints after delivery has settled. Bound archive scans by date/run and retain the original-body conflict check. | Self: capstone_flow.py scan uses default-consistency scans; replay.py fingerprints entire tables and decisions prefix, and outcomes() retains only duplicate_skipped lines | Idempotency / verification | M | Yes, before using this helper as a general recovery tool |
| 7 | Make the integration resumable with a run manifest written before any upload or POST, plus per-ticket stage checkpoints. On retry reuse exact event bodies and IDs; never select a fresh ticket set after a partial run. Automate coverage checks for both model-scored and policy-review decisions. | Self: flow.json is written only after all decisions complete; first all-high-value trial was stopped before cancellation and final run corrected selection | Delivery / integration | M | Yes |
| 8 | Package regression evidence for stale-event state preservation, model timeout/fallback, partial emission failure, same-ID conflicts and poison-to-DLQ recovery. Verify dispositions for failed records rather than only showing an empty queue. | Self: final capstone run proves happy-path scoring, one policy review and duplicates; earlier-day failure evidence is separate | Failure recovery | M | Yes |
| 9 | Add explicit replay-horizon controls: enforce the idempotency retention horizon and require pinned-reference/model dry-run comparison plus human approval for old-event rebuilds. Do not send beyond-horizon events into the live queue by default. | Self: successful replay covers the current run/state only; trace note explicitly does not prove all failure modes | Recovery / governance | M | Yes |
| 10 | Teardown evidence is complete; broader production cost controls remain: reconcile retention/configuration with Day 9 WATCH decisions and define ongoing model spend controls. Never infer zero resources from workload tests. | Self: authorized Lab 5 cleanup and before/after inventories in `day10/capstone/artifacts/cleanup-akhil/`; SageMaker endpoint, generated config/model and course buckets are absent | Cost | S | Teardown done; ongoing production budgets/retention remain future work |
| 11 | Prove human review resolution, not just MANUAL_REVIEW creation: establish an accountable reviewer channel, pending-review age monitoring, an authorized correction contract and an auditable resolution outcome. | Self: MSUAK4 remains OPEN_REVIEW in SQL; no human resolution was performed in this run | HITL | M | Yes |

## Original peer-feedback disposition and acceptance criteria (historical snapshot)

Source for all D-items: `day10-darshan@529fa3e:day10/reviews/m10-review-of-akhil.md`.
This source reviewed `b1142c5`, before this backlog update; its score has not been changed or rescored by us.
Owner for follow-up: Akhil, with assistant support. P1 = address before broader financial use or claiming evidence
complete; P2 = next hardening increment. No due date or trainer approval is invented.

The user authorized either remediation or explicit deferral. For this backlog-focused change, implementation and
new evidence collection are **explicitly deferred**, not silently dropped. Existing test results and the captured
single-decision-per-ticket run remain historical evidence; none of the following rows is marked fixed.

| ID | Peer finding / checklist rows | Decision and priority | Reason for deferral / current limit | Acceptance criteria for closure | Backlog link |
|---|---|---|---|---|---|
| D1 | Fix 1: commit raw trace, query, test, alarm and DLQ evidence; row 12 also lacks committed AI history | Accepted; evidence packaging deferred, P1 | The trace note has query IDs and hashes but local raw run files remain git-ignored. A curated package must distinguish original-run output from later recollection and exclude credentials/contact payloads. This update does not pretend summaries are raw output. | Commit sanitized command/output artifacts, capture timestamps, source and deployed versions, checksums and collection status. Include a short authentic prompt/rejected-output excerpt and label it as an excerpt, not a complete transcript. Verify every cited path from a clean checkout. | Items 5 and 13 |
| D2 | Fix 2: multiple decisions can multiply a ticket's fare in SQL 13/14; SQL 15 can retain a resolved review | Accepted; SQL remediation deferred, P1 | Confirmed by inspection of the DISTINCT-decision joins: DISTINCT is not one row per ticket. The six-ticket run contains one stored primary decision per ticket, so its totals are not shown wrong. A tested change must separate approved-refund accounting from latest review state; blindly choosing the latest decision can incorrectly remove an earlier refund. | Implement the decision aggregation and adversarial regression cases specified in item 12 below. Assert one settlement row per issued ticket, each issued fare counted once, approved refund retained after a later duplicate rejection, current review status only, and currency-separated totals. Re-run the original six-ticket verification and preserve both result versions. | New item 12 |
| D3a | Fix 3 / rows 3 and 7: stale events, poison-to-DLQ, timeout fallback and dispositions not shown for this run | Accepted; new failure demonstrations deferred, P2 | The final run exercises scoring, policy review and duplicate deliveries, not these failures. Prior-day references alone do not supply the missing raw evidence. Do not alter the assessed estate merely by updating a backlog. | Package pinned prior-day evidence where available; otherwise use an isolated, labeled test run. Include stale ticket state before/after, five attempts plus dlq.observed for the same message, R-NOMODEL output and recovery trace. Explain every nonzero queue/DLQ count and disposition; do not purge queues. | Item 8 |
| D3b | Fix 3 / row 11: an open-review SQL row does not prove delivery to the reviewer channel | Accepted; delivery proof deferred, P1 | MSUAK4 is OPEN_REVIEW, but the submitted evidence has no matched inbox notification or delivery metric. No human resolution is claimed. Avoid inbox.py as a passive evidence collector because it consumes/deletes messages. | Capture the subscription filter and non-destructive delivery evidence correlated to this run as far as the available telemetry allows. State the limits of aggregate metrics. Keep receipt/channel delivery separate from actual authorized human resolution. | Item 11 |
| D3c | Fix 3 / row 9: missing logging-contract output and unchanged managed logging permissions | Accepted; audit/check artifacts and IAM fix deferred, P1 | A screen-sharing warning and synthetic input do not constitute a logging-contract or least-privilege audit. This backlog edit changes no permissions and asserts no fresh compliance result. | Run the contract checker on the identified run/log window, retain counts and output, and inspect decisions for forbidden fields. Replace the overly broad logging policy, review the permission diff and prove a new stream works. Scope the evidence to the workloads/windows actually checked. | Items 3 and 5 |
| D3d | Fix 3 / row 10: cleanup and stopped-trial artifacts not accounted for by a teardown report | Accepted; cleanup explicitly deferred pending approval, P1 before sandbox closure | No cleanup has been run. Resource and data deletion require explicit approval for the named teardown. Assessment evidence must be exported first. An empty live estate cannot be inferred from the current submission. | After explicit approval, run the specified cleanup script for Akhil's estate; include the trial artifacts in its scope, retain exit/output and verify the final resource inventory. Document any leftovers or sandbox expiry rather than claiming deletion succeeded. | Item 10 |

### 12. Settlement and review-state hardening (Darshan fix 2)

Affected files: `day10/capstone/sql/13_projected_settlement.sql`, `14_settlement_totals.sql`, `15_open_reviews.sql`.
Source: incoming peer review fix 2; confirmed self-inspection. Area: money / reconciliation. Effort: M.
Status: **accepted, deferred; blocks broader multi-decision use**.

- Deduplicate retransmitted copies by decision identity and detect conflicting content rather than arbitrarily choosing
  a different amount. Exclude ancillary conflict records from financial effects according to the decision contract
  (the peer recommends primary records with decision_id = event_id); do not hide conflicts from audit evidence.
- Build one issued-ticket row per ticket/currency. Aggregate valid approved refunds separately from the latest
  business state, then join one financial/state summary per ticket. Never count the issued fare again for another event.
- A later R-DUPREFUND rejection must not erase the earlier APPROVE refund. Conversely a review later closed by a valid
  resolution must not remain in open reviews. Define how stale/non-advancing decisions affect latest-state selection;
  do not assume the largest arrival timestamp is authoritative. Tie-breaking and correction handling need the reviewed
  event/state contract; the six-ticket capstone does not itself demonstrate a completed correction workflow.
- Test fixtures must include: the original single-decision case; identical re-emission; conflicting decision copies;
  APPROVE then R-DUPREFUND; ancillary R-CONFLICT; review then valid resolution; stale arrival; timestamp tie; missing
  decision; and different currencies. Check exact identities, row cardinality and Decimal totals, not counts alone.

### 13. Durable AI-use and submission provenance (Darshan row 12)

Source: incoming review row 12 and fix 1. Area: evidence / AI use. Effort: S. Status: **accepted, deferred**.
Keep an authentic sanitized request/output excerpt from this session showing the all-high-value selection correction.
The existing trace note describes the correction, but it is not the original prompt/output artifact; do not relabel it
as one. Link the excerpt, final selection code, coverage test and scored/review outputs. Retain no credentials,
production payloads or raw contact fields in the package.

## From workshop to production: the three changes proposed first

1. **Security and controlled delivery.** Scope workload roles and replay permissions, use separate deployment
   environments and a reviewed CI/CD path. Require golden tests, determinism, logging-contract checks and representative
   scored/review coverage before promotion. Make integration retries deterministic using the run checkpoints in item 7.
   Acceptance: repeatable deployment, a reviewed permission diff, a new-stream logging check and no duplicate business
   submissions after an intentionally interrupted run.
2. **Operational recovery and human ownership.** Complete estate-wide alarms with measurable thresholds and runbooks,
   test the failure/recovery cases in item 8, and establish review ownership. Harden the replay tool before granting it
   production send permissions. Acceptance: every injected failure has a classified trail, a recovery action and a
   recorded disposition; no mixed replay outcome can be reported as UNCHANGED.
3. **Financial correctness and completion.** Before using the SQL for multiple decisions per ticket, close D2/item 12
   with tested financial aggregation and current review state. Then integrate real booking events and remittance
   matching rather than changing the label on projected settlement. Acceptance: issued fare is counted once per
   ticket/currency, approved refunds survive later duplicate rejections, resolved reviews are no longer open, every
   expected event is accounted for by identity, and Decimal totals reconcile. The current result remains a projection.

D2 and durable evidence D1 are immediate follow-up priorities from the incoming review; the list above groups broader
production work, not permission to defer financial correctness behind unrelated features. These proposals now include
Darshan's attributed findings; no trainer or participant sign-off on production readiness is asserted.

## A prompt that worked well in this capstone

The participant constrained the task to **Labs 0–3 (Build It + Prove It)**, required use of LABS.md and the Day 10 PDF,
reserved Defend It initially, and instructed the assistant not to assume missing information. The follow-up explicitly
selected `day10-akhil` and required code and evidence to be committed/pushed. This is a concrete prompt sequence from
this session, not a claim about which prompt the participant personally considers best across the whole course.

Why it was effective: bounded scope, named source instructions, explicit Git destination and evidence requirements,
and a requirement to stop for clarification rather than silently substitute a missing model. The implementation was
checked against an actual six-ticket run, exact-ID reconciliation, zero over-refunds, recorded scoring and a replay
with unchanged fingerprints. The supplied determinism test remained a separate claim.

## AI output challenged and corrected

The first selection algorithm chose six high-value tickets. Validating all six did not prove model-path coverage:
each would have bypassed scoring for policy review. The trial was stopped before cancellation submission. Selection
was changed to one high-value fare and five lower fares; the verified run recorded five inference.scored lines and one
R-HIGHVALUE review. Add a regression test so this property is enforced, not dependent on manual inspection.

## Status and assessment follow-up

- This file separates completed, evidence-backed remediation at the top from the broader production roadmap and historical deferrals.
- The captured run's six decisions, settlement totals and replay result are not changed by writing this backlog.
- Incoming peer feedback: **incorporated**, Darshan's review at `day10-darshan@529fa3e`, reviewed Akhil commit `b1142c5`, score 18/24. All three main fixes and the related checklist gaps have explicit D-item dispositions above.
- Remediation status: D1, D2, reviewer-channel proof, logging proof and the focused batch logging policy are addressed with committed artifacts; D3a distinguishes live poison evidence from simulated timeout/stale tests. D3d is now closed by explicitly authorized deletion and independently verified empty inventories; shared SAM bootstrap infrastructure is intentionally outside the learner-estate scope. See the current remediation record, not the historical deferral table, for status.
- Additional verification: Day 4 scoreboard returned 22/23 on Windows (structure 13/13, unit 13/13, logging 6/6, functional 3/4). `day4/tests/test_functional.py:81` uses `str(p.relative_to(tmp))`, producing backslashes for the expected S3 key; the processor writes forward-slash keys. The failed case is `test_zones_are_byte_identical_to_day3`. Supplied tests were not edited. Cross-platform fixture hardening remains a separate issue; no full Day 4 pass is claimed.
- Trainer critique: **not supplied**; none invented. The peer's historical score is retained without claiming a new assessment.
- Cleanup: **not performed by this task**; explicit approval is still required, and the estate must not be marked empty until the approved teardown and inventory check complete.
