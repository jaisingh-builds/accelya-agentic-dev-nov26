# Business Requirements Document: Cancellation and Refund Decisions

- **Source:** `docs/REFERENCE_ARCHITECTURE.md` (agreed Day 2, 25 Nov 2026), which this BRD restates as business requirements. Design choices (services, queues, tables) stay in that document.
- **Standards:** `AGENTS.md`, `docs/LOGGING_CONTRACT.md`. Synthetic data only.
- **Status:** draft for HITL review (`docs/HITL_REVIEW_TEMPLATE.md`).

## Problem statement

Airlines and agencies send ticket cancellations that may lead to a refund. Today, nothing guarantees that a cancellation gets exactly one refund decision. A resent or retried cancellation could be refunded twice. A refund could exceed what the passenger paid. A cancellation could also disappear with no decision at all. Finance cannot prove, for a given day, that every cancellation received was decided and that the refunds paid add up. Refund reviewers have no single, audited way to approve or reject the cases that need a human.

## Scope

**In scope**
- Receiving cancellation events for individual tickets (one PNR can hold several tickets)
- Deciding each event: APPROVE, REJECT or MANUAL_REVIEW, with a refund rule id
- A human review channel for MANUAL_REVIEW cases, with the outcome recorded as a new event
- Keeping every accepted event and every decision for audit and reconciliation
- Daily reconciliation, over-refund check and settlement totals
- Alerting a human when processing fails or stalls
- Re-processing past events with the same result, and previewing the effect of a rule change

**Out of scope**
- Paying the refund (decisions are handed to payments; payment itself is another system)
- Changes to the refund rules themselves (the Day 2 rules are an input)
- Collecting or storing passenger names or contact details
- Partial-ticket or per-coupon refunds

## Functional requirements

**FR-1 Event intake.** The platform accepts cancellation events containing `event_id`, `event_type`, `pnr`, `ticket_number`, `airline_code`, `fare_class`, `od_pair`, `journey_date`, `departure_status`, `no_show_flag`, `fare_amount` (a string with exactly 2 decimals), `currency` and `cancellation_timestamp`. Malformed events are refused at the door and the sender is told.
*Acceptance:* an event with `fare_amount` sent as the number `8450.00` or the string `"8450.0"` is refused with a client error; `"8450.00"` is accepted.

**FR-2 One decision per event.** Every accepted event ends in exactly one recorded decision. Nothing is dropped silently.
*Acceptance:* for any closed day, distinct `event_id`s received = distinct `event_id`s decided + those parked for operator action (FR-12).

**FR-3 Never refund twice.** A resent event with the same `event_id` and identical content produces no new decision. The same `event_id` with **different** content goes to MANUAL_REVIEW (`R-CONFLICT`) and alerts operations. A second cancellation for an already refunded ticket is rejected (`R-DUPREFUND`).
*Acceptance:* sending the same event three times gives one decision; changing its fare and sending it again gives `R-CONFLICT`.

**FR-4 Never refund more than was paid.** The fare in the event is a claim. It is checked against the booking record, and a mismatch goes to MANUAL_REVIEW (`R-FAREMISMATCH`).
*Acceptance:* an event whose fare differs from the booking record by 0.01 is not approved.

**FR-5 Order per PNR.** Events for the same PNR are decided in the order of `cancellation_timestamp`. An event older than the last one decided for that ticket is rejected (`R-STALE`).
*Acceptance:* two events for one PNR sent in reverse order give the same final ticket state as when they are sent in order.

**FR-6 Ticket lifecycle.** Each ticket follows the states NONE → REVIEW / REFUNDED / CLOSED with the transitions and rule ids in REFERENCE_ARCHITECTURE §5.
*Acceptance:* the golden test file covers every §5 row and matches the expected decisions.

**FR-7 Automatic escalation.** Refunds at or above a high-value threshold per currency (`R-HIGHVALUE`) and refunds with a high risk score (`R-RISK`) go to MANUAL_REVIEW. If the risk score is unavailable, the refund goes to MANUAL_REVIEW (`R-NOMODEL`) instead of being approved.
*Acceptance:* with the risk service switched off, no event is APPROVED.

**FR-8 Reviewer decision.** A refund reviewer approves or rejects an open review by sending a correction event through a separate, reviewer-only channel. The decision records the `reviewer_id`. Reviewers never edit stored data directly.
*Acceptance:* a correction sent through the cancellations channel is refused; a correction for a ticket not in REVIEW is rejected (`R-DECIDED`).

**FR-9 Notifications.** Reviewers are notified of each MANUAL_REVIEW, and payments is notified of each decision. Notifications contain identifiers only: decision, rule id, `event_id`, `correlation_id`, masked PNR.
*Acceptance:* no notification contains a fare, refund amount or passenger name.

**FR-10 Reconciliation and settlement.** Every day the business can see (a) the reconciliation in FR-2, (b) an over-refund check that returns zero rows on a healthy day, and (c) approved refund totals per business date and currency.
*Acceptance:* the three reports run for a closed day and the reconciliation balances.

**FR-11 Replay and preview.** Past events can be re-processed and give the same decisions. A proposed change to rules, thresholds or the model can be previewed over the last 7 days, showing which decisions would change, without changing any real decision.
*Acceptance:* the golden file decided twice, plus once after a replay, gives byte-identical decision sets.

**FR-12 Operator alerts.** Failed events, stuck PNRs, conflicts and processing errors alert the on-call person. A failed event is only re-processed after its root cause is recorded and fixed.
*Acceptance:* a poisoned event triggers an alert within the agreed time (OQ-6).

**FR-13 Open-review follow-up.** Tickets in REVIEW for more than 24 hours are listed daily for the team lead.
*Acceptance:* a review opened 25 hours ago appears in the list; one opened 23 hours ago does not.

## Non-functional requirements

- **Correctness:** the same event, rules, reference data and model version always give the same decision (FR-11). All money is exact decimal with round-half-up, never floating point.
- **Volume:** about 2,000 events a day and a peak of 50 a minute, with no backlog older than 5 minutes at peak.
- **Security:** only authorised senders can submit, only reviewers can correct, and nobody can inject an event that skips validation. Data is encrypted and nothing is public.
- **Observability:** logs follow `docs/LOGGING_CONTRACT.md`, with `correlation_id` on every record and identifiers and counts only: no fares, refund amounts or names.
- **Auditability:** every accepted event, every decision (with the rule, reference data, model and code versions it used) and every refused request can be traced.
- **Cost:** no fixed cost when idle. Cost grows with event volume, not with time.

## Data handling

| Store | What it holds | Retention |
|---|---|---|
| Event archive | every accepted event, unchanged | OQ-3 |
| Decisions | one record per event with its versions | OQ-3 |
| Quarantine | invalid events, by reason | 30 days (design value; OQ-3) |
| Idempotency record | proof an event was decided | 90 days (= replay horizon) |

- `passenger_name` and `contact_email` are never logged, notified or put in decision records. Producers should stop sending them.
- Stored data cannot be deleted by any user. Who may read quarantine and decisions is OQ-4.

## Open questions for the business

1. What is the `high_value_threshold` per currency (`R-HIGHVALUE`)?
2. Which timezone defines the settlement `business_date`? It defaults to UTC until Accelya confirms.
3. How long must the event archive, the decisions and quarantine be kept (regulatory and audit needs)?
4. Which roles may read quarantine, decisions and the review context?
5. Is maker-checker (a second reviewer) required above a higher threshold? If so, what is the threshold?
6. How fast must operations be alerted, and what is the response time for an open review beyond the 24 h listing?
7. What risk score counts as "high" (`R-RISK`), and who owns that threshold?
8. Who approves a rules, threshold or model change after the preview (H5)? The author can't approve their own change.
