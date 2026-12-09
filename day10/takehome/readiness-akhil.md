# Take-home · Baggage-delay compensation readiness

Participant: `akhil` · Proposal: `day10/takehome/ARCHITECTURE.md`, v0.9
Assessment: document review, not a deployment or test of the proposed system.
Verdict: **not ready for production**. AI-assisted draft submitted for participant review; no independent human sign-off is claimed.

## Findings against the 12-row checklist

Line numbers refer to the supplied ARCHITECTURE.md. RISK means a specified design choice is unsafe or incomplete;
MISSING means the proposal supplies no sufficient evidence, not that an unspecified control certainly does not exist.

| # | Area | Status | Design quotation / evidence | Finding |
|---|---|---|---|---|
| 1 | Correctness and scope | RISK | L3: “pay the passenger an interim compensation automatically”; L34: “tested manually with five scans in dev” | No golden rule cases, schema tests, determinism or payment-boundary failure tests. Clarify whether eligibility is per delayed bag, journey or compensation claim, including the cap's scope. Five manual scans do not establish correctness. |
| 2 | Idempotency | RISK | L20: “the baggage system resends on timeout”; L24: “with PutItem”; L25: “calls the payment provider” | No conditional claim acquisition or provider idempotency key is specified. A retry after provider success but before acknowledgement can pay twice. scan_id alone may also differ across repeated scans for the same entitlement. |
| 3 | Ordering | RISK | Diagram L9: “SQS standard queue”; L20: “Scans can arrive out of order” | A delayed scan can arrive after a delivery/resolution scan. No event-time state machine or stale-event rule is described. Define per-claim business ordering and tie-breaks. FIFO grouping can help arrival order but cannot repair producer event-time disorder. |
| 4 | Money | RISK | L23: “fare * 0.1 (Python float), capped at 100 in the booking currency” | Use Decimal and explicit currency precision/rounding, validate nonnegative fare/currency and define the cap's meaning. Persist the applied rule version and amount. No over-compensation invariant or rounding boundary tests are shown. |
| 5 | Reconciliation | RISK | L27: “lists the payments table and emails finance a CSV” | A table row is not evidence the provider paid: PutItem precedes the external call. Reconcile expected claim IDs, provider idempotency/receipt IDs and terminal statuses, with pending/unknown/failed cases explained. Do not use equal counts as proof. |
| 6 | Traceability | RISK | L25: “logs print(f\"paid {pnr} {passenger_name} {amount}\")” | This line leaks sensitive fields and lacks required structured correlation, boundary and attempt fields. Persist identifiers linking scan, claim and provider receipt; retain enough audit evidence to rebuild the journey without logging the payload. No durable raw-event archive is specified. |
| 7 | Failure paths | RISK | L22: “p99 4 s, no timeout configured”; L26: “whole batch fails ... maxReceiveCount not set, no DLQ” | Ten sequential booking reads at p99 already consume about 40 s of a 60 s invocation, before payment calls; this is illustrative, not a deterministic upper bound. Configure dependency deadlines and an overall budget, FIFO-aware/standard-queue-appropriate partial responses, bounded retry/redrive and a DLQ with an observed trail and recovery procedure. |
| 8 | Observability | MISSING | L31: “No alarms yet (we will watch the dashboard)” | No actionable alarms, SLOs or runbooks are supplied. Require oldest age, retry/DLQ depth, failed/unknown payments, dependency errors/latency and unresolved review age, with fact-based thresholds and an accountable responder. |
| 9 | Security | RISK | L19: “API key auth”; L24: “passenger_name, email”; L32: “one role with AmazonDynamoDBFullAccess and AmazonSQSFullAccess” | API keys are not sufficient identity/authorization for a production payment trigger. Separate least-privilege roles and scoped resources. Minimize stored personal data and define access/encryption/retention. Explicit logging includes PNR, name and amount; the proposal is not privacy-safe as written. |
| 10 | Cost | RISK | L31: “never expire”; L35: “Lambda is cheap” | Unbounded retention and repeated dependency/payment calls can dominate cost. Size from scan volume, retries, log ingestion, table capacity and provider charges. Add retention, budgets, concurrency limits and lifecycle/cleanup policies; do not infer costs from Lambda alone. |
| 11 | Human review | MISSING | L3: “pay ... automatically”; L27: “emails finance a CSV” | No review channel, ownership, dispute process or authorized resolution event is specified for ambiguous eligibility, excessive repeat scans or unknown provider outcomes. A nightly email is not an explicit compensation exception workflow. |
| 12 | AI use | MISSING | L34: “tested manually with five scans in dev” | No prompt, generated output or challenged AI finding is supplied. AI use may not have occurred; do not infer that it did. If used, retain sanitized provenance and review/test evidence; otherwise explicitly declare not used. |

## Three changes required before production

1. **Durable claim/payment state plus provider idempotency and reconciliation.** Define the entitlement identity with
   the business owner; conditionally create a payment intent and record PENDING, SUCCEEDED, FAILED or UNKNOWN states.
   Use the same stable provider idempotency key on every retry. A transactional outbox can atomically record the
   intent and dispatch request, but cannot make an external payment call part of the DynamoDB transaction.
   Failure prevented: provider accepts payment, response is lost, Lambda retries. Without provider deduplication the
   passenger can be paid twice. Reconcile UNKNOWN through the provider's receipt/status API; operations/finance sees
   and owns unresolved claims. If the provider offers no idempotency/status contract, automated retries of ambiguous
   payments must pause for reconciliation rather than claim exactly-once behavior.
2. **Business-event state machine and bounded recovery.** Store event time and tie-break identity, reject stale
   transitions, use Decimal with explicit rounding and versioned eligibility policy, and add golden/replay/chaos tests.
   Set booking/payment timeouts within the function budget and use partial-batch failures, bounded retries and a DLQ.
   Failure prevented: a delivered bag's older DELAYED_24H scan arrives late, or one stalled booking read holds ten scans
   until timeout. The state machine prevents stale compensation; queue-age/DLQ alarms notify on-call of stuck claims.
3. **Security, privacy and operational ownership gates.** Replace shared full-access policies with per-service scoped
   roles, authenticate/authorize scan producers, use identifier-only structured logs and protected minimal audit data.
   Set retention and budgets, and route unknown/contested payments to a human with resolution tracking.
   Failure prevented: a replaying or unauthorized producer triggers compensation repeatedly while logs expose passenger
   details; unbounded retries/log retention grow costs without a page. On-call sees bounded-error alarms, finance sees
   reconciliation exceptions, and security can attribute access without inspecting contact payloads.

## Diagram correction · replace direct payment dispatch with a durable intent/outbox boundary

```mermaid
flowchart LR
    C["compensate: validate claim and event-time state"] -->|"conditional transaction: intent + outbox"| D[("DynamoDB: claim state and outbox")]
    D -->|"stream: durable dispatch"| W["payment dispatcher"]
    W -->|"POST /pay with stable claim idempotency key"| P["Payment provider"]
    P -->|"receipt/status"| W
    W -->|"persist outcome"| D
    W -->|"bounded retries exhausted"| Q["DLQ and on-call"]
    R["scheduled reconciliation / human exceptions"] -->|"query ambiguous provider outcome"| P
    R -->|"authorized resolution"| D
```

This changes the compensate-to-provider boundary, not the upstream baggage architecture. Dispatch remains at-least-once;
provider idempotency and reconciliation are still required. The PENDING intent must not be labelled PAID merely because
it was written. Any stream/dispatch failure also needs a monitored recovery path.

## AI use and a challenged finding

Actual participant prompt authorizing this follow-up: **“complete the missing points”**, following the pending list
that included the take-home assessment. The assistant was given the take-home README, architecture proposal and
12-row checklist. This is a short authentic task excerpt, not a fabricated full transcript or a claim of unaided work.

Candidate assistant recommendation considered and rejected in this assessment: **“Switch SQS standard to FIFO and the
compensation pipeline becomes exactly-once.”** Rejected because FIFO does not reorder late producer events by business
time, and neither queue deduplication nor Lambda completion makes the external provider call atomic. Retain business
state checks, a durable intent, stable provider idempotency keys and explicit ambiguous-outcome reconciliation.
This is a reasoning check performed in preparing this assessment, not feedback attributed to a trainer or peer.

Participant should review this AI-assisted assessment before treating it as their personal final sign-off.
