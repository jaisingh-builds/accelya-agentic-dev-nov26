# BRD - Cancellation refund-decision process

**Author:** Akhil (business analyst)  ·  **Source:** `docs/REFERENCE_ARCHITECTURE.md` (agreed Day 2)
**Status:** Draft 1 for review  ·  **Data:** synthetic only

## Problem statement

When a passenger or agent cancels a ticket, finance must decide the refund: approve it, reject it, or
send it for manual review. Today that decision is inconsistent and risky. The same cancellation can be
processed twice and refunded twice; a refund can exceed what the booking record actually says; events
can be lost with no record of why; and manual judgement calls leave no audit trail. The people who feel
this are the **settlement/finance team** (who over- or under-pay and cannot reconcile), the **refund
reviewers** (who have no consistent queue or context), and **on-call operations** (who cannot see
failures). The business needs every cancellation to end in exactly one recorded, explainable decision.

## Scope

**In scope**
- Turning each cancellation event (and each reviewer correction) into exactly one recorded refund decision: `APPROVE`, `REJECT`, or `MANUAL_REVIEW`, each with a rule id.
- Ordering per `pnr`, money correctness against the booking record, duplicate/idempotency handling, manual review, audit, and daily reconciliation.

**Out of scope**
- Actually paying refunds (settlement/payment execution).
- The booking source-of-truth system and the risk-scoring model internals.
- Ticket-issue **file** validation (a separate pipeline).

## Functional requirements

- **FR-1 One decision per event.** Every cancellation event ends in exactly one recorded decision.
  *Acceptance:* for any event replayed any number of times, the count of recorded decisions for that `event_id` is exactly 1.
- **FR-2 Ordering per PNR.** Events for one `pnr` are decided in `cancellation_timestamp` order; a later-arriving older event does not overturn a newer one.
  *Acceptance:* an event whose `cancellation_timestamp` precedes the ticket's last processed event is rejected with `R-STALE`.
- **FR-3 Money correctness.** The event's `fare_amount` is a claim; the booking record is the truth. Refunds use 2-decimal money and never exceed the booking fare; a ticket is never refunded twice.
  *Acceptance:* a fare that disagrees with the booking record yields `MANUAL_REVIEW` (`R-FAREMISMATCH`); a second refund on an already-refunded ticket yields `REJECT` (`R-DUPREFUND`); no approved refund per `ticket_number` exceeds the booking fare.
- **FR-4 Determinism.** The same event with the same rule and model versions produces the same decision on every retry, redrive, and replay.
  *Acceptance:* each decision record stores the rule/model/version pins; replaying an archived event with those pins reproduces the identical decision.
- **FR-5 Duplicate and conflict handling.** A repeat of the same event is ignored; a repeat with a *changed* payload is escalated.
  *Acceptance:* same `event_id` + same payload → skipped (no new decision); same `event_id` + different payload → `MANUAL_REVIEW` (`R-CONFLICT`) plus an operations alert.
- **FR-6 Manual review (human-in-the-loop).** Defined cases (fare mismatch, high value, high risk, model unavailable, conflict) go to a refund reviewer, who acts **only** through a correction event, never by editing data.
  *Acceptance:* a reviewer outcome is recorded as a correction decision (`R-REVIEWED`) carrying the `reviewer_id`; the ticket leaves the review state; no decision is ever changed by a direct data edit.
- **FR-7 Audit.** Every accepted event is archived unchanged; every rejected request is visible; every decision is recorded with its rule id and `correlation_id`.
  *Acceptance:* for any `event_id`, the original event and its decision (with rule id and correlation id) can both be retrieved.
- **FR-8 Reconciliation.** The business can confirm, per closed day, that nothing was lost or over-refunded.
  *Acceptance:* distinct accepted events = distinct recorded decisions + events still parked for retry; the over-refund check returns zero rows.

## Non-functional requirements

- **Correctness:** money in `Decimal`, 2 decimals, `ROUND_HALF_UP`; no floats anywhere in refund maths.
- **Security:** least-privilege access per role; corrections accepted only from the reviewer channel; `fare_amount`, `passenger_name` and `contact_email` are never logged, never in notifications, never in decision records.
- **Observability:** one JSON log record per step with a `correlation_id` and identifiers/counts only (never fares or names); failures alarmed to a human.
- **Scalability:** sustain 2,000 events/day (~60k/month) with peaks of 50/min without loss of ordering or decisions.
- **Cost:** pay-per-use; no component sized for idle; reporting scans bounded.

## Data handling

- **Raw/archive:** every event exactly as received, retained for the full replay horizon (proposed 90 days) as the recovery and audit source.
- **Decisions:** one immutable decision record per event (decision, rule id, version pins, correlation id), retained for reconciliation and settlement reporting.
- **Quarantine (by reason):** invalid payloads, keyed deterministically, retained ~30 days. Readable only by reviewers and on-call, because it may contain raw event fields; never exposed in notifications.
- **No customer PII or money values** appear in logs, metrics, or notifications - only in the archive and decision store, access-controlled.

## Open questions for the business

1. What is the settlement timezone for deriving `business_date` (default UTC until confirmed)?
2. What is the `high_value_threshold` per currency that forces manual review?
3. Is maker-checker (a second reviewer) required above a higher refund threshold?
4. What is the authoritative booking source of truth, and its lookup availability/SLA?
5. What is the target review turnaround (proposed 24 h) before escalation?
6. What are the production retention periods for archive, decisions, and quarantine?
