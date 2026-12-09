# Day 10 · Presentation and human-review pack

Participant: Chandra · Branch: `day10-chandra` · Evidence run: `chandra-d10-001`

This is an AI-assisted preparation pack, written in a natural presentation/review style for the responsible people to adapt. Recorded technical results are factual; suggested opinions are drafts. No presentation, independent score, trainer comment, personal rejection of an AI output or refund approval is represented as already completed.

## Deliverables for the five steps

| Step | Ready-to-use material | What the person must supply |
|---|---|---|
| 1. Present | `m10-presentation-chandra.pptx`, PDF copy, PowerPoint speaker notes and `m10-walkthrough-chandra.md` | Deliver the talk; record date and audience |
| 2. Independent peer review | Evidence brief and draft review wording below; official `m10-readiness-review.template.md` | An actual independent assessment, scores, reviewer identity and verdict |
| 3. Trainer critique and backlog | Briefing note, questions and proposed priorities below; `m10-backlog-chandra.md` | Trainer's actual feedback and agreed actions |
| 4. High-value refund review | Identified case, proposed holding rationale and unfilled disposition record below | Authorized business checks, named owner and actual decision |
| 5. AI reflection and take-home | First-person draft and verification record below; `../takehome/readiness-chandra.md` | Personal acceptance/amendment/rejection and submission decision |

Paths above are relative to this directory unless stated otherwise. Full technical evidence is in `../design/m10-trace-chandra.md`.

## 1. Presentation: opening, closing and delivery record

The editable deck has seven core slides, suggested timings totalling five minutes, and one evidence appendix. Speaker notes contain the spoken draft. The PDF is a portable slide copy and does not replace the PowerPoint speaker notes.

### Opening draft

> My capstone brings together ticket validation, container enrichment, event-driven refund decisions and projected settlement. I tested the connected flow with six tickets and followed one PNR through the recorded evidence.
>
> There are two important scope boundaries. Booking data is seeded rather than supplied through booking events, and settlement is projected rather than matched against remittance. No external payment was made in this training run.

### Result summary to speak naturally

> All six event IDs reconciled successfully, and the over-refund check returned no findings. Five eligible decisions were scored by the model; the high-value case went directly to manual review under the rules.
>
> In INR, the gross fare was 104,924.48, approved refunds were 11,328.93 and projected net was 93,595.55. One review remains open, so this is not a claim that every refund has been completed.
>
> I then replayed the archived events with fresh deduplication IDs. Every one was observed as a duplicate skip, and the full hashes of the idempotency table, ticket table and decision records remained unchanged.

### Closing draft

> The strongest evidence is the identity-based reconciliation and the observed replay outcomes, not simply successful deployment or an HTTP response. The remaining priorities are booking-event integration, actual payment/remittance reconciliation and a safe, audited human-review workflow. I would like the review circle to challenge those priorities and identify the three most important gaps.

Delivery date/time: ____________________

Audience/circle: ____________________

Questions asked and my response: __________________________________________

Presentation recording or evidence reference, if required: ________________

Do not rerun the original flow just to refresh a slide. It deliberately refuses an already-started run ID. Use the historical trace and query references; current-estate checks require current credentials and an appropriate time window.

## 2. Peer-review brief and draft comments

### Evidence brief for the reviewer

- Local capstone tests: 20/20; recorded local golden suites and determinism results are in the trace note.
- Live flow: six refund decisions, five model scores, all six expected IDs reconciled.
- Money: zero over-refund findings; currency-specific decimal totals; one R-HIGHVALUE review remains open.
- Replay: six exact duplicate-skipped outcomes, unchanged full hashes and counts of six in all three durable evidence sets.
- Logging/operations: 64 sampled application lines conformant; three m8 alarms OK; source queue and both DLQs empty at the recorded check.
- Limitations: file/job-level batch lineage; no new failure-injection drill or complete current IAM/cost review in this pass; no implemented business-review resolution workflow.

### Suggested review wording, for an independent reviewer to verify and adapt

> The capstone has a coherent end-to-end story and makes its scope boundaries explicit. The evidence supports the six-ticket flow, identity-based reconciliation and replay idempotency for the demonstrated run. The distinction between seeded booking, projected settlement and actual payment is important and should remain visible in the presentation.
>
> The replay evidence is a particular strength: it accounts for every expected event and compares durable state rather than assuming FIFO deduplication prevented processing. The zero over-refund result and currency-separated totals are also useful checks.
>
> I would not treat this successful run as production approval. The batch trace still requires source-key/manifest linkage, the current estate needs stronger failure-path evidence, and the IAM, cost and human-resolution gaps need explicit decisions. My final scores should reflect evidence I have personally inspected, not the participant's provisional self-review.

These are proposed comments, not an actual peer's words. Do not sign or attribute them to another person without their own review.

Use all twelve rows of `m10-readiness-review.template.md`. Its scoring is 0 missing, 1 partial/unsupported and 2 shown with evidence. Keep the participant's assistant-assisted self-score separate from the independent score.

Actual reviewer: ____________________ · Review date/time: ____________________

Reviewed branch/revision: ____________________

Actual total: ____ / 24 · Verdict: [ ] ready [ ] ready after fixes [ ] not ready

Three findings personally verified, with file/query/log evidence:
1. ____________________________________________________________________
2. ____________________________________________________________________
3. ____________________________________________________________________

One strength compared with the reviewer's own implementation: ______________

If Chandra reviews a different participant, create `m10-review-of-<their-id>.md` from the official template using that participant's actual branch and evidence. No peer identity or results have been invented here.

## 3. Trainer critique: briefing and proposed backlog

### Briefing draft

> The local and live tests support the capstone demonstration, including a six-event replay with unchanged durable state. I have kept the known gaps visible rather than calling the system production ready. I would value feedback on the file/job-to-PNR linkage, the missing current failure-drill evidence and the safest sequence for implementing review resolution and actual settlement.

### Questions to ask

1. Is the demonstrated batch-to-PNR linkage sufficient for the course, and what should production lineage add?
2. Which current failure drills and IAM/cost checks are required before sign-off?
3. Should safe review resolution and payment/remittance reconciliation precede booking-event integration?
4. What evidence would demonstrate that a human decision has been applied exactly once and is auditable?
5. Which three changes should be prioritised first, and what acceptance evidence should each require?

### Proposed priorities for discussion, not trainer-approved commitments

| Priority | Proposed improvement | Why it matters | Acceptance evidence | Proposed owner role |
|---|---|---|---|---|
| 1 | Authenticated, auditable, idempotent review resolution | Listing MANUAL_REVIEW does not complete the business process | Authorized reviewer, durable decision reference, duplicate-safe resolution and reconciled outcome | Business reviewer + refund engineering |
| 2 | Payment/remittance reconciliation | Projected settlement does not prove actual funds movement | Intent-to-confirmation-to-settlement matches, uncertainty handling and exception ownership | Settlement engineering + finance |
| 3 | Booking events and identifier-only lineage | Seeded reference data and file-level logs limit integration and traceability | Versioned booking contracts, source lineage and one-ticket evidence across boundaries | Booking integration + platform engineering |

Security, failure recovery and cost gates apply to all three increments. Proposed owner roles are not assignments; named owners and dates must be agreed by people.

Trainer: ____________________ · Critique date/time: ____________________

| Actual feedback | Agreed change or reason not adopted | Named owner | Target date | Backlog reference |
|---|---|---|---|---|
| | | | | |
| | | | | |
| | | | | |

After the discussion, update `m10-backlog-chandra.md`. Retain the source of each finding: scope gap, self-review, peer review or actual trainer critique. Do not relabel a proposed finding as trainer feedback.

## 4. High-value refund: case brief and decision record

### Known case

| Field | Recorded value |
|---|---|
| PNR | ZX3RX5 |
| ticket_number | 098-7700000191 |
| event_id / decision_id | evt-41298038d5071e4c9d77f27c |
| correlation_id | chandra-d10-001-ZX3RX5 |
| decision / rule | MANUAL_REVIEW / R-HIGHVALUE |
| Notification | Observed with masked PNR ZX****; not deleted |
| Current documented position | Open; no authorized human disposition recorded |

### Proposed holding rationale, not a completed business decision

> The automated flow correctly held this ticket for a high-value review. I recommend retaining the hold until an authorized reviewer confirms the booking, cancellation eligibility, applicable rule/reference versions, currency, proposed amount and prior refunds. The successful pipeline and projected-settlement report are not sufficient authority to release a refund.
>
> Once the reviewer has the necessary evidence, the decision should be recorded with a rationale and applied through an authenticated, audited and duplicate-safe workflow. This capstone does not implement that workflow, so the review form alone must not be treated as a payment instruction.

Authorized reviewer checks:

- [ ] Reviewer authority and identity confirmed.
- [ ] Booking, ticket and cancellation matched to this exact event and decision.
- [ ] Applicable rule/reference versions and monetary calculation verified.
- [ ] Prior approved refunds, conflicting activity and supporting evidence checked.
- [ ] Actual decision and reasons recorded below.
- [ ] If implementation is proposed, trainer/business authorization and a supported safe workflow agreed separately.

Actual reviewer: ____________________ · Decision date/time: ____________________

Actual decision: [ ] approve [ ] reject [ ] request more information

Amount/currency if applicable, independently verified: ____________________

Decision rationale and evidence: _________________________________________

Implementation authorization/reference: __________________________________

Outcome verified, or reason still open: ___________________________________

Do not hand-edit DynamoDB, delete the notification to imply resolution, or resend the original cancellation expecting it to approve the review. No funds move by completing this document.

## 5. Personal AI-use reflection and take-home acceptance

For the trainer-assessed submission sequence and a reflection based on the participant's actual correction of the submission workflow, see [m10-submission-chandra.md](m10-submission-chandra.md). Trainer feedback is received after submitting for assessment, not something to invent before sending. Separate course requirements such as peer review and cleanup must still be completed or declared pending.

### First-person reflection draft: read and amend before adopting

> I used an assistant to help develop the integration flow, reconciliation SQL, replay verifier and supporting review material. I constrained the work to local execution first, then authorized live AWS testing after the profile was configured. The technical claims in the final evidence note are tied to recorded test results, logs, query IDs and replay fingerprints.
>
> A useful correction came from testing: the assistant's initial booking selection included a fare class that failed the actual batch validator. The selection was changed to validate candidates before choosing the six tickets. This reinforced the value of checking generated code against the real rules instead of treating plausible output as correct.
>
> For the take-home architecture review, the central concerns are duplicate or uncertain compensation, event ordering, decimal money handling, bounded dependency failures, reconciliation and explicit human ownership. I will verify the cited proposal passages and the suggested priorities before accepting the draft. The assistant's self-corrections are not a substitute for my own recorded judgement.

### Personal judgement: choose a real example, not a fabricated rejection

Possible finding to assess: “Changing to FIFO would, by itself, prevent duplicate compensation.”

Possible response, **only if it reflects your actual judgement after review**:

> I would reject that conclusion because transport ordering does not atomically commit an external payment or stop two different scans from claiming the same entitlement. The design also needs durable business idempotency and a way to reconcile an uncertain payment outcome.

This example is a suggested discussion point, not a statement that Chandra previously received or rejected that exact assistant output. For the course record, quote or reference an actual output from the retained history.

Actual output/finding I reviewed and its source: ___________________________

My actual decision: [ ] accepted [ ] amended [ ] rejected

My reason and supporting evidence: _______________________________________

### Take-home acceptance checklist

- [ ] Read `../takehome/ARCHITECTURE.md` independently.
- [ ] Check the twelve findings and quotations in `../takehome/readiness-chandra.md` against the proposal.
- [ ] Confirm the three production priorities and diagram correction reflect my judgement.
- [ ] Record my real accepted/amended/rejected AI finding and reason.
- [ ] Keep AI assistance disclosed and remove any wording I cannot personally support.
- [ ] Review the final revision before any separately authorized submission.

Participant review date: ____________________

Changes I made to the assistant draft: ____________________________________

My acceptance decision and reason: _______________________________________

## Final hand-off

The materials are prepared. Completion requires the actual talk, independent review, trainer discussion, authorized refund disposition or documented hold, and personal reflection. Record those outcomes in the fields above; do not pre-fill them as completed.

Cleanup, inbox deletion, refund implementation, commit and push remain separate actions requiring appropriate approval. Creating this pack performs none of them.
