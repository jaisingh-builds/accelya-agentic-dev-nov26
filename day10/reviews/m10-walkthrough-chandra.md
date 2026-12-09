# Part B · Human steps and five-minute walkthrough

Participant: chandra · Branch: `day10-chandra` · Demonstrated run: `chandra-d10-001`

Status: live tests completed on 2026-12-09. Presentation, independent peer review, trainer critique and the high-value refund decision are NOT recorded as completed. This document provides speaking points and blank records for the people performing those steps; it does not grant approval.

Evidence: `day10/design/m10-trace-chandra.md`. Supporting drafts: `m10-review-chandra.md`, `m10-backlog-chandra.md` in this directory, and `day10/takehome/readiness-chandra.md`.

Presentation: [editable PowerPoint with speaker notes](m10-presentation-chandra.pptx) and [PDF slides](m10-presentation-chandra.pdf). The seven core slides have suggested timings totalling five minutes, followed by an evidence appendix. All five hand-offs also have ready-to-adapt prose and decision records in [the human-review pack](m10-human-review-pack-chandra.md).

## 1. Before the presentation

- [ ] Read the trace note and rehearse the script below once.
- [ ] Open the five SQL files, the recorded query execution IDs and the replay proof referenced by the trace note.
- [ ] Clearly distinguish seeded booking, projected settlement and actual payment. This capstone made no external payment.
- [ ] Identify the current branch/revision honestly: Day 10 files remain uncommitted. The deployed decider's CODE_VERSION `4a58ca6` is not a commit containing the new local capstone scripts.
- [ ] Arrange the course review circle: four participants, each presenting for five minutes followed by four minutes for the other three to score the evidence.
- [ ] Hide credentials, API keys and passenger details before sharing the screen.
- [ ] Use the saved UTC trace when demonstrating the historical run. A last-30-minutes query will not retrieve an old run indefinitely. If a live estate is required, confirm current sandbox identity and re-source the environment first; do not claim the recorded health checks describe a later session.

## 2. Five-minute presentation: suggested speaking points

### Minute 0–1: scope and architecture

> My capstone connects ticket validation, container enrichment, event-driven refund decisions and projected settlement. Booking data is seeded from shared reference files; I have not implemented booking-event integration. Settlement is projected, not matched against remittance, and no external payment was made.
>
> Module 4 validates the issued tickets, Module 5 produces curated data, and the Modules 6–8 event flow decides cancellations. The completed demonstration is run chandra-d10-001.

Show: the service-boundary table in the trace note. Explain where each hop is synchronous or asynchronous, which principal calls it and how a failure is surfaced. Do not turn this into a command-by-command deployment recap.

### Minute 1–2: follow one ticket

> I traced PNR RW2DUG, ticket 098-7700000186. At 15:13:16 UTC the processor received, validated and processed the batch. The enrichment job finished at 15:13:43. At 15:14:22 the decider logged inference.scored and refund.decided under chandra-d10-001-RW2DUG.
>
> The batch boundary is a limitation: those logs describe the file and job, not an independent per-ticket trace. I connect the PNR using the source filename, source_line and run manifest rather than claiming a per-ticket batch log exists.

Show: trace-note section 1 and the three PNR-specific CloudWatch messages: batch.archived, inference.scored and refund.decided.

### Minute 2–3: show correctness and reconciliation

> All six expected event IDs reconciled as OK. I compared identities with the local run manifest, not just counts. The over-refund query returned zero findings, and all six curated tickets were present without duplicates.
>
> In INR, gross fare was 104,924.48, approved refunds were 11,328.93 and projected net was 93,595.55. One high-value review remains open. For RW2DUG specifically, fare was 2,710.50, approved refund 2,032.88 and projected net 677.62.

Show: queries 11–15 and their recorded results. Explain that query 14's unresolved-ticket count of zero does not mean no human reviews: awaiting_review is one, and the status is PROJECTED_WITH_OPEN_REVIEWS. MANUAL_REVIEW is not a paid refund.

### Minute 3–4: explain replay versus determinism

> The local golden-stream test passed 3/3 for fresh-state determinism. That is different from replay idempotency against existing live state.
>
> Replay chandra-d10-001-replay-86bba7dd preserved the original bodies and PNR groups, but used new deduplication IDs. Every one of the six events was observed as refund.duplicate_skipped. After the settling windows, the full idempotency-table, ticket-table and decision-record hashes were unchanged, with six records in each.
>
> Athena then showed two archived deliveries but still one publication and one decision ID per event. The archive grows by design; it is not included in the unchanged-state assertion.

Show: trace-note section 3. Explain that durable event/payload idempotency and ticket-state handling provide the protection, not queue deduplication alone. A successful replay does not establish an unlimited guarantee beyond retention.

### Minute 4–5: limitations, operations and AI judgement

> The three deployed m8 alarms were OK after the run. The source queue and both DLQs were empty. All 64 sampled application log lines conformed to the logging contract. Day 10 does not deploy an m9 dashboard, so I do not claim one exists here.
>
> My main production gaps are booking-event integration, actual payment/remittance reconciliation and an authenticated human-review resolution workflow. I also need current failure-drill, IAM and cost evidence before a production-readiness claim.
>
> The assistant's initial ticket selection included a fare class rejected by the real batch validator. The assistant corrected selection to validate candidates first. This is an assistant self-correction; my personal review decision about an AI output is recorded separately after I actually make it.

Show: the backlog and provisional self-review. The provisional score is not independent approval. Ask for the reviewers' three highest-priority fixes.

## 3. Questions to prepare for

| Question | Point to explain |
|---|---|
| Does HTTP 200 prove a refund? | No: it proves acceptance, not downstream decision, human approval or payment. |
| Why only five model scores for six decisions? | The high-value ticket went to review under the rules before scoring. |
| Why does replay not refund twice? | Existing durable idempotency is checked before recomputing a decision; the six outcomes and unchanged state were observed. |
| Does FIFO solve business ordering completely? | No. PNR grouping and stale-event/state checks serve different purposes. Do not claim a new live stale-event drill was performed in this estate. |
| Where is money exact? | Existing rules use Decimal/ROUND_HALF_UP; curated data and SQL use decimal types; totals remain separated by currency. |
| Are all failure paths proven? | No. This successful run is not a fresh poison/DLQ or model-timeout drill. Keep that checklist gap visible. |
| Is the platform production ready? | No such sign-off is claimed. Explain the remaining business, security, cost, recovery and human-review gaps. |

## 4. Independent peer review: what the people must do

The course requires reviewing another participant, not signing your own assistant-assisted draft as a peer review. Give your reviewers this branch, trace evidence and an honest revision identifier. When reviewing someone else, use their evidence and create their required `m10-review-of-<their-id>.md` from the course template; do not copy Chandra's results into their assessment.

Score each row 0 = missing, 1 = partial/unsupported, 2 = shown with evidence. Leave scores blank until an actual reviewer assesses the work.

| # | Area | Evidence or question for the reviewer | Actual score |
|---|---|---|---|
| 1 | Correctness/scope | Local suites and six live decisions; confirm the presenter says seeded/projected aloud. | |
| 2 | Idempotency | Six exact replay outcomes plus unchanged full table/decision hashes. | |
| 3 | Ordering | Inspect PNR grouping and stale-event handling; identify evidence not exercised live today. | |
| 4 | Money | Decimal path, zero over-refund findings, only approved refunds deducted. | |
| 5 | Reconciliation | All six expected IDs OK before and after replay; no unexplained missing/extra/overlap. | |
| 6 | Traceability | RW2DUG CloudWatch trail; explicitly assess the file-level batch boundary. | |
| 7 | Failure paths | Request poison-to-DLQ and timeout/fallback evidence; current healthy queues alone are insufficient. | |
| 8 | Observability | Three m8 alarms observed OK; inspect Day 9 thresholds and runbook evidence separately. | |
| 9 | Security | Logging samples conformed; least-privilege and retention/access assertions still need review. | |
| 10 | Cost | Check Day 9 WATCH decisions, retention and eventual cleanup evidence; no current all-clear is claimed. | |
| 11 | HITL | Notification observed with masked PNR; verify a named person accepts ownership and records disposition. | |
| 12 | AI use | Prompt/output evidence plus one genuine participant rejection or amendment with a reason. | |

Reviewer name: ____________________ · Reviewed branch/revision: ____________________

Review date/time: ____________________ · Total: ____ / 24

Verdict: [ ] ready  [ ] ready after fixes  [ ] not ready

Three most important fixes, each with evidence:
1. ____________________________________________________________________
2. ____________________________________________________________________
3. ____________________________________________________________________

One thing the presenter did better: ______________________________________

Presenter response/disagreement with reasons: ___________________________

## 5. Trainer critique and backlog record

Bring the circle's scores and strongest evidence to the trainer. Ask:

- Are the seeded-booking and projected-settlement claims appropriately limited?
- Is the file/job-to-PNR trace linkage acceptable, and what lineage improvement matters first?
- Which missing failure-path, security or cost evidence blocks course completion versus production readiness?
- Is ownership and resolution of MANUAL_REVIEW sufficiently defined?
- Which three improvements should be delivered first, and why?

Trainer name: ____________________ · Critique date/time: ____________________

| Trainer's actual feedback | Evidence/gap | Agreed action | Owner | Target date | Backlog reference |
|---|---|---|---|---|---|
| | | | | | |
| | | | | | |
| | | | | | |

After the critique, update `m10-backlog-chandra.md` with actual findings, effort, priority and production necessity. Keep booking events and remittance scope gaps visible. The existing backlog was prepared before trainer critique; do not attribute its content to a trainer unless they actually supplied it.

## 6. Open high-value refund: authorized human decision

This is additional business follow-up, not permission to pay or mutate the training system.

| Field | Recorded evidence |
|---|---|
| Run | chandra-d10-001 |
| PNR / ticket | ZX3RX5 / 098-7700000191 |
| Event / decision ID | evt-41298038d5071e4c9d77f27c |
| Correlation | chandra-d10-001-ZX3RX5 |
| Status / rule | MANUAL_REVIEW / R-HIGHVALUE |
| Notification | Observed with masked PNR ZX****, not deleted; ownership/disposition not yet recorded |

Authorized reviewer checklist:

- [ ] Confirm authority to decide this review and record the reviewer identity/time.
- [ ] Match the ticket, booking reference, event, rule/reference versions and currency using approved access.
- [ ] Recalculate eligibility and any proposed amount under the authorized business rules; do not infer an approved payment from the projected-net report.
- [ ] Check prior approved refunds and potential duplicate or conflicting activity before any resolution.
- [ ] Record approve/reject/request-more-information, with rationale and evidence.
- [ ] If resolution is to be implemented, agree an authenticated, audited, idempotent workflow with the trainer. This capstone does not implement it. Do not hand-edit DynamoDB, delete the notification as a substitute for resolution, or resend the original cancellation expecting it to approve the review.
- [ ] Verify any subsequently authorized state change and reconciliation separately. A decision recorded in this form alone does not change AWS state or move funds.

Reviewer: ____________________ · Date/time: ____________________

Decision: [ ] approve  [ ] reject  [ ] request more information

Authorized amount/currency, if applicable: ____________________

Rationale and evidence: __________________________________________________

Implementation approval/reference, if applicable: ________________________

Verified outcome or reason still open: ___________________________________

## 7. Participant AI-use reflection and take-home acceptance

- [ ] Independently read `day10/takehome/readiness-chandra.md` and verify the proposal quotations and findings.
- [ ] Keep or reference the actual prompt/output history without credentials or passenger details.
- [ ] Record one AI output YOU personally rejected or amended; an assistant correcting itself is not your personal judgement.

Actual output/finding reviewed: __________________________________________

My decision and reason: __________________________________________________

Evidence supporting my decision: _________________________________________

The take-home draft and self-review are assistant-assisted, not peer or trainer sign-off. Submit only after making and recording your own review decisions.

## 8. Completion and separate approvals

- [ ] Presentation actually delivered; date/audience recorded: ____________________
- [ ] Independent review completed in the required peer file.
- [ ] Trainer critique actually received and backlog updated.
- [ ] High-value review has a named owner and documented disposition or reason it remains open.
- [ ] Participant AI-use reflection and take-home acceptance completed.
- [ ] Human reviewer has considered any proposed merge/submission under the repository HITL requirements.

Cleanup and git submission are separate actions, not implied by filling this guide. The estate was last left deployed; request cleanup explicitly when ready. No cleanup, inbox deletion, refund resolution, commit or push is performed by creating this document.
