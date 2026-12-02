# Business Requirements Document: Cancellation and Refund Decision Pipeline

- **Status:** Draft 1 for business review. Nothing is built from it until a human review is done with `docs/HITL_REVIEW_TEMPLATE.md`.
- **Source:** `docs/REFERENCE_ARCHITECTURE.md` (agreed in class, Day 2, 25 Nov 2026). Where this document and `AGENTS.md` disagree, `AGENTS.md` wins.
- **Data:** synthetic only. Airline vocabulary: `pnr`, `ticket_number`, `airline_code`, `fare_class`, `od_pair`, `fare_amount`.

---

## 1. Problem statement

When a passenger cancels, a refund decision has to be made for each `ticket_number`. Three groups feel the pain if that decision is wrong or late:

- **Finance and settlement** lose money if a ticket is refunded twice, or refunded for more than the booking record says. They also need to reconcile every decision afterwards.
- **Refund reviewers** receive unclear or duplicated cases and cannot see why a refund was held back.
- **Operations** hear about failures late, and cannot show an auditor what happened to a given event.

The business requires one pipeline in which every cancellation event ends in **exactly one recorded decision** (`APPROVE`, `REJECT` or `MANUAL_REVIEW`), the same event always gets the same decision, and people decide the cases that are not clear.

## 2. Objectives

| # | Objective | Measure |
|---|---|---|
| O-1 | Never refund twice | Zero tickets with more than one approved refund |
| O-2 | Never refund more than the booking record says | Over-refund check returns zero rows |
| O-3 | Every event has exactly one recorded decision | Reconciliation balances for every closed day |
| O-4 | Same event, same decision, on every retry, redrive and replay | Determinism test passes (identical decisions across 3 runs) |
| O-5 | People decide unclear and high-value cases | Every `MANUAL_REVIEW` reaches a reviewer and is closed by a recorded outcome |
| O-6 | Failures reach a human | Alarms notify on-call |

## 3. Scope

**In scope**
- Receiving cancellation events from producers, and reviewer corrections from the reviewer channel.
- Checking each event, keeping strict order per `pnr`, and ignoring repeated events.
- Deciding a refund per `ticket_number` using the agreed refund rules, a booking-record check and a risk score.
- Routing unclear and high-value cases to reviewers, and recording the reviewer's outcome.
- Archiving every accepted event and recording every decision, so both can be queried and reconciled.
- Alerting people to failures, and replaying archived events for recovery.

**Out of scope**
- Payment execution itself. The pipeline hands approved refunds to a payments queue, and payments dedupes on `decision_id`.
- Changing refund rules, thresholds or the risk model outside the change process in section 7.
- Orchestration with Step Functions, and streaming platforms such as Kinesis Data Streams or MSK (stated non-goals).
- Real passenger-facing communication.

## 4. Business volumes and constraints

| Item | Value |
|---|---|
| Volume | 2,000 cancellation events a day (about 60,000 a month); peak 50 a minute |
| Ordering | Strict per `pnr` |
| Refund unit | One `ticket_number` (a `pnr` can hold several tickets) |
| Region and platform | AWS, `us-east-1`, infrastructure as code (`AGENTS.md`) |
| Cost | Reference estimate about $1-2 a month at this volume, excluding the risk model (list price, not a commitment) |

## 5. Functional requirements

Each requirement has an *Acceptance* test. `Arch` points to the section of `docs/REFERENCE_ARCHITECTURE.md` it comes from.

### Intake

**FR-1 Event intake.** The platform accepts a cancellation event from a producer, checks it against the agreed event contract, and acknowledges it only after it is safely queued. Malformed requests are refused and never queued. *Arch: §3, hop 1.*
*Acceptance:* a valid event gets an accepted response; an event with a bad `pnr` format gets a 400 and does not appear in the archive.

**FR-2 Event contract.** An event carries `event_id` (unique, the idempotency key), `event_type` (`cancellation` or `refund_correction`), `pnr`, `ticket_number`, `airline_code`, `fare_class`, `od_pair`, `journey_date`, `departure_status`, `no_show_flag`, `fare_amount`, `currency` and `cancellation_timestamp`. *Arch: §3.*
*Acceptance:* each field rule in the contract is rejected when broken, one test per rule.

**FR-3 Fare is a string with two decimals.** `fare_amount` must be text with exactly 2 decimals (for example `"8450.00"`). A number, a boolean or `"8450.0"` is rejected as `REJECT`, `R-INVALID`. *Arch: §4.*
*Acceptance:* the three bad forms are rejected; `"8450.00"` is accepted.

**FR-4 Separate channels.** Cancellations and corrections arrive on separate routes with separate credentials. Only the reviewer channel can send `refund_correction`. *Arch: §5a.*
*Acceptance:* a `refund_correction` sent on the cancellation route is refused; a producer credential cannot call the corrections route.

**FR-5 Order per PNR.** Events for the same `pnr` are decided in the order they were sent. Events for different `pnr` values do not block each other. *Arch: hop 2, hop 5.*
*Acceptance:* two events for one `pnr` produce decisions in sent order; a failing event holds back only later events of its own `pnr`.

### Repeats and conflicts

**FR-6 Same event, same result.** A producer may retry with the same `event_id`. A repeated event is not decided again: the original decision is returned or re-sent, and one refund results. *Arch: hop 5, step 5b.*
*Acceptance:* the same event sent twice gives one decision record; a repeat after a crash re-sends the stored decision without recomputing it.

**FR-7 Same event_id, different content.** If an `event_id` arrives again with different content, it is not accepted. It becomes `MANUAL_REVIEW`, `R-CONFLICT`, and on-call is alerted. *Arch: §5, H3.*
*Acceptance:* two events with one `event_id` and different `fare_amount` produce a `R-CONFLICT` decision and an alert.

### Decisions

**FR-8 Decision states.** Each ticket moves through the states NONE, REVIEW, REFUNDED and CLOSED, and each event gets one of the rules in architecture §5 (for example `R-NOSHOW`, `R-DEPARTED`, `R-FLEX`, `R-DUPREFUND`, `R-STALE`). *Arch: §5.*
*Acceptance:* a golden test file covers every row of the state table and matches the expected decisions.

**FR-9 No double refund.** A cancellation for a ticket that is already `REFUNDED` is `REJECT`, `R-DUPREFUND`. *Arch: §5.*
*Acceptance:* a second cancellation for a refunded ticket is rejected and the refunded amount does not change.

**FR-10 Booking record is the truth.** The fare on the event is checked against the booking record. A mismatch is `MANUAL_REVIEW`, `R-FAREMISMATCH`. *Arch: §4.*
*Acceptance:* an event whose fare differs from the booking record is held for review and no refund is paid.

**FR-11 Old events do not overwrite newer ones.** An event older than the last event for that ticket (by `cancellation_timestamp`, ties by `event_id`) is `REJECT`, `R-STALE`. Business time comes from the event, never from the time of processing. *Arch: §5.*
*Acceptance:* an older event arriving late is rejected and the ticket state is unchanged.

**FR-12 High-value and risky refunds go to a person.** An otherwise approved refund at or above the high-value threshold is `MANUAL_REVIEW`, `R-HIGHVALUE`. A high risk score is `R-RISK`. If the risk model is unavailable, the result is `MANUAL_REVIEW`, `R-NOMODEL`, never an automatic approval. *Arch: §5, hop 5.*
*Acceptance:* a refund above the threshold and a simulated model outage both stop at `MANUAL_REVIEW`.

**FR-13 Exact money.** Refund amounts are calculated in exact decimal arithmetic with round-half-up to 2 decimals, never floating point, and travel as text. *Arch: §4, `AGENTS.md`.*
*Acceptance:* a set of fares that round at the half cent produces the expected amounts, and no amount is a float anywhere.

**FR-14 Decision pins.** Every decision records the versions it was made with (rules, reference data, model, code, schema). *Arch: hop 5, step 5e.*
*Acceptance:* each decision record contains all five pins.

**FR-15 Every event has one decision record.** Every row of the state table writes a decision record, including rejections and invalid payloads. No event disappears silently. *Arch: §5.*
*Acceptance:* events in the archive = events with a decision record + events still in the dead-letter queue.

### Human review

**FR-16 Reviewer notification.** A `MANUAL_REVIEW` decision notifies refund reviewers with `event_id`, `refund_rule_id` and `correlation_id`. The message holds no passenger details and only a masked `pnr`. *Arch: hop 7, H1.*
*Acceptance:* the notification contains those three identifiers and none of the personal fields.

**FR-17 Reviewer decision as an event.** A reviewer closes a review by sending a `refund_correction` event (`APPROVE` or `REJECT`) with their `reviewer_id`. Reviewers never edit data directly. The ticket leaves `REVIEW` and the decision is recorded as `R-REVIEWED`. *Arch: §5a.*
*Acceptance:* a correction for an open review moves the ticket to `REFUNDED` or `CLOSED`; a correction for a ticket that is not in review is `REJECT`, `R-DECIDED`.

**FR-18 Review context.** A reviewer can look up the decision record and the archived event for a case. *Arch: H1.*
*Acceptance:* the saved review query returns both for a given `event_id`.

**FR-19 Review deadline visibility.** A ticket in `REVIEW` for more than 24 hours appears in a daily list for the team lead. *Arch: H2.*
*Acceptance:* a review opened 25 hours ago appears in the list; one opened 1 hour ago does not.

### Audit, reconciliation and recovery

**FR-20 Archive every accepted event.** Every accepted event is archived before any decision is made. Requests refused at intake are visible in access logs. *Arch: hop 5 step 5a, hop 6.*
*Acceptance:* every accepted `event_id` is found in the archive.

**FR-21 Reconciliation.** For a closed day, distinct events archived = distinct events decided + events in the dead-letter queue. *Arch: hop 8.*
*Acceptance:* the reconciliation query returns a balanced result for a test day.

**FR-22 Over-refund check.** Approved refund amounts per `ticket_number` never exceed the booking fare. *Arch: hop 8.*
*Acceptance:* the check returns zero rows on test data, and returns the row when a bad record is planted.

**FR-23 Settlement totals.** Approved refund totals can be produced per business date and currency, in exact decimals. *Arch: hop 8.*
*Acceptance:* totals match a hand-calculated test set.

**FR-24 Failed events are held, not lost.** An event that keeps failing is moved, with the later events of the same `pnr`, to a dead-letter queue and alarmed. It is redriven only after the cause is written down and fixed. *Arch: hop 3, H4.*
*Acceptance:* a poison event arrives in the dead-letter queue after the retry limit and raises an alarm.

**FR-25 Replay.** Archived events can be replayed in order for recovery. Completed events are skipped; un-sent decisions are re-sent. Corrections for wrong decisions are made as new correction events, never by re-running old events through the money path. *Arch: hop 10, H6.*
*Acceptance:* replaying a day of events produces no new refunds and an identical set of decisions.

### Change control

**FR-26 Rule, threshold or model changes are reviewed.** A change to the rules, high-value threshold or model is approved by a reviewer other than the author, with a report of how past decisions would change (dry run over the last 7 days). The dry run never touches live data. *Arch: H5.*
*Acceptance:* the dry run writes a difference report only; no queue message or state change results.

## 6. Non-functional requirements

- **Correctness:** same event plus same rule and model versions gives the same decision on every retry, redrive and replay. No amount is ever a float.
- **Security:** each channel has its own credential, and nobody can put an event on the queue except the validated intake route and the replay job. Reviewers act only through events.
- **Observability:** logs follow `docs/LOGGING_CONTRACT.md`: one JSON object per line, `correlation_id` on every line, identifiers and counts only. `fare_amount`, `refund_amount`, passenger names and emails are never logged or sent in notifications.
- **Scalability:** the pipeline handles 2,000 events a day and a peak of 50 a minute without losing order.
- **Availability and alerting:** alarms cover the dead-letter queue, a stuck `pnr`, errors and throttling, 5xx and 4xx rates, delivery freshness and business signals such as conflicts and review volume. Alarms notify the on-call email.
- **Cost:** reference estimate of $1-2 a month at the stated volume (list price).
- **Retention:** log retention is 7 days in the labs and 30 days in production; idempotency records are kept 90 days (the recovery horizon). Other retention is an open question.

## 7. Human review points (summary)

| # | Point | Who | Trigger |
|---|---|---|---|
| H1 | Refund review | Refund reviewer | `MANUAL_REVIEW` |
| H2 | Review deadline | Team lead | Review open over 24 hours |
| H3 | Conflicting event | On-call and producer owner | Same `event_id`, different content |
| H4 | Dead-letter redrive | On-call | Dead-letter alarm |
| H5 | Rule, threshold or model change | Reviewer (not the author) | New pins |
| H6 | Correction batch | Reviewer and team lead | Reconciliation finds wrong decisions |
| H7 | Learning loop | Rules and model owner | Weekly |

## 8. Traceability to the architecture

| Business requirement | Architecture |
|---|---|
| FR-1, FR-2, FR-3, FR-4 | §3 event contract, hop 1 |
| FR-5 | hops 2 and 5 |
| FR-6, FR-7 | hop 5 step 5b, §5 |
| FR-8 to FR-15 | §4 money rules, §5 state machine, hop 5 |
| FR-16 to FR-19 | §5a, hop 7 |
| FR-20 to FR-25 | hops 3, 6, 8 and 10 |
| FR-26 | §5a H5, hop 10 dry run |

## 9. Assumptions

- The booking record is available as a pinned reference for the labs and as a live lookup in production.
- Producers keep the same `event_id` on every retry of an event.
- Reviewers are a defined, named group with their own credential.

## 10. Open questions for the business

1. What is the **high-value threshold**, per currency, above which a refund needs a person? (The architecture names the threshold but gives no value.)
2. What is the **settlement time zone** used to assign a `business_date`? (The architecture defaults to UTC until Accelya confirms.)
3. How quickly must a decision be made after an event arrives? No target time is stated.
4. How quickly must a reviewer act? The only stated figure is the 24-hour visibility point (H2): is that also the deadline?
5. How long must the archive, decision records and quarantined payloads be kept? Only the 90-day idempotency horizon and the log retention are given.
6. Is **maker-checker** (a second reviewer confirms) needed for refunds above a second, higher threshold in production? If yes, what is that threshold?
7. Who is allowed to read the archive and decision records, and who counts as a refund reviewer?
8. What is the expected behaviour for a **partial** refund or a ticket changed after cancellation? The state table covers whole-ticket decisions only.
9. Should `passenger_name` and `contact_email` be dropped by every producer? The architecture recommends it for production but does not require it.
10. Which refund rules apply beyond the Day 2 set, and who owns changes to them?
