# Part B · Improvement backlog

Participant: `akhil` · Branch: `day10-akhil` · Assessed run: `akhil-d10-002`

Submission is assessed through GitHub, as confirmed by the participant. No live presentation is claimed.
No trainer critique or incoming peer review of Akhil's capstone has been supplied. The items below are known scope
gaps and AI-assisted self-review findings, not invented trainer feedback. Reviewing Darshan does not constitute a
review of Akhil; the artifact-packaging comparison below is an observation from that review, not feedback from Darshan.
Effort S/M/L is relative scope, not a completion-time estimate. All items are proposed and not implemented here.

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
| 10 | Complete cost and teardown evidence: reconcile actual retention/configuration with the Day 9 WATCH decisions, control model endpoint spend, and capture the final resource inventory after approved cleanup. Never infer zero resources from successful workload tests. | Self: deployment remains for assessment; cleanup has not been run or approved as part of this backlog task | Cost | S | Yes; cleanup before ending the sandbox, only when authorized |
| 11 | Prove human review resolution, not just MANUAL_REVIEW creation: establish an accountable reviewer channel, pending-review age monitoring, an authorized correction contract and an auditable resolution outcome. | Self: MSUAK4 remains OPEN_REVIEW in SQL; no human resolution was performed in this run | HITL | M | Yes |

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
3. **Financial completion.** Integrate real booking events and remittance matching rather than changing the label on
   projected settlement. Acceptance: every expected ticket/event is accounted for by identity, currency-safe Decimal
   totals reconcile, and open reviews/disputes remain visible until their authorized resolution. The current result
   remains a projection until this is demonstrated.

These are self-review proposals, not an assertion of participant or trainer sign-off. Their rank can change after assessment.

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

- This file records improvements, not fixes already completed.
- The captured run's six decisions, settlement totals and replay result are not changed by writing this backlog.
- Incoming assessment feedback: **not supplied**. Add it with its actual source when available.
- Cleanup: **not performed by this task**; do not mark the estate empty until the approved teardown and inventory check complete.
