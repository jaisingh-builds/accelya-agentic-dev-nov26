# Take-home · Baggage-delay compensation readiness review

Participant: chandra · Proposal: ARCHITECTURE.md v0.9 · Review: assistant-assisted draft for participant acceptance.

**Verdict: NOT READY for automatic compensation.** This is a static design assessment, not a deployed-system audit. No payments, emails or AWS operations were performed. RISK means the proposal contains a concrete unsafe design; MISSING means the required control/evidence is not described, not proof it does not exist elsewhere.

## 1. Findings against all twelve checklist rows

Evidence below quotes `day10/takehome/ARCHITECTURE.md` with its line numbers. Checklist: `day10/reviews/m10-readiness-review.template.md`.

| # | Area | Verdict | Quoted design evidence | Finding and required evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | RISK | L21: “If the scan status is `DELAYED_24H`”; L34: “tested manually with five scans in dev” | The eligibility contract does not define bag identity, delay episode, entitlement, authoritative event time, arrival corrections or allowed currencies. Five manual scans do not establish correctness. Agree versioned business acceptance cases, including resolved delay, duplicate eligibility and currency-specific boundaries, before automatic compensation. |
| 2 | Idempotency | RISK | L20: “the baggage system resends on timeout”; L24: “writes ... to the `payments` table with `PutItem`”; L25: “calls the payment provider (`POST /pay`)” | No conditional entitlement claim, payload conflict check or provider idempotency key is described. A database write and external payout are not one transaction. A timeout after a successful payment can cause another payout on redelivery. Use a stable business entitlement key, conditional durable state, a transactional payment intent/outbox, provider idempotency and ambiguous-result reconciliation. Deduplication by scan_id alone cannot prevent two different scans claiming the same entitlement. |
| 3 | Ordering | RISK | L9: “SQS standard queue: bag-events”; L20: “Scans can arrive out of order” | No stale-event comparison or conditional bag/entitlement state transition is specified. An old delayed scan can arrive after an arrival scan and trigger inappropriate compensation. Compare authoritative event time and deterministic tie-break/version against stored state. FIFO may serialize arrivals by an appropriate business group, but cannot repair producer-time disorder or replace stale-state protection. |
| 4 | Money | RISK | L23: “`fare * 0.1` (Python `float`), capped at 100 in the booking currency” | Binary floating point is inappropriate for monetary rules. Currency scale and rounding are unspecified; a numeric cap of 100 is not necessarily the same business policy in every currency. Use decimal strings/Decimal with approved rounding and currency-specific scale/caps, and store the applied rule version. Do not infer a universal cap from a training example. |
| 5 | Reconciliation | MISSING | L27: “A nightly job lists the payments table and emails finance a CSV” | Exporting intended payments does not match accepted scans, unique entitlements, provider acknowledgements and bank settlement by stable identifiers. No detection of missing, repeated, uncertain or excess compensation is described. Require a ledger with explicit PENDING/CONFIRMED/UNKNOWN/FAILED outcomes, provider references, an exception queue and a reconciled settlement report. |
| 6 | Traceability | RISK | L25: “`print(f"paid {pnr} {passenger_name} {amount}")`” | This line neither supplies the logging contract nor distinguishes attempted from confirmed payout. It also exposes personal and financial data. Carry correlation_id beside the event, and log only approved identifiers, boundary, message, attempt, code_version and bounded error type/code. Keep provider/decision references in access-controlled audit records rather than passenger details in general logs. |
| 7 | Failure paths | RISK | L22: “p99 4 s, no timeout configured”; L26: “the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ)” | Ten serial PSS lookups at a stated p99 of 4 seconds already illustrate 40 seconds of a 60-second function budget before payment/database work; this is an illustration, not a bound or a predicted batch p99. No explicit application timeout, whole-record deadline, dependency retry budget or poison-event exit is specified. Configure bounded calls and deadlines, partial batch responses, finite retry/redrive policy, DLQ trail and human disposition. Distinguish bad data from transient dependency failure. Queue visibility configuration is not supplied and must be verified rather than assumed. |
| 8 | Observability | MISSING | L31: “No alarms yet (\"we will watch the dashboard\")” | A dashboard without active notification does not establish on-call detection. Define queue-age and unresolved-compensation SLOs, DLQ detection, dependency failure/latency and payment-uncertainty signals; choose thresholds from measured volumes and response objectives. Name the responder and attach runbooks. Test notification delivery and recovery; a healthy Lambda invocation count is not proof of correct payouts. |
| 9 | Security | RISK | L19: “API key auth”; L24: “passenger_name, email”; L32: “both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`”; L33: “one account for dev and prod” | Caller identity/authorization, key rotation and anti-replay controls are not adequately specified by an API-key label. Broad shared roles prevent least-privilege separation. Split ingest/compensation/payment privileges, scope actions to actual queues/tables/log groups and use authenticated, authorized producers. Remove PII from logs; justify any stored PII with encryption, retention and access controls. Isolate development from production. |
| 10 | Cost | MISSING | L31: “retention \"never expire\"”; L35: “Lambda is cheap” | No workload-based estimate or idle/failure scenario is provided. Unbounded retries, persistent logs, PSS/payment calls, queue requests and nightly scans all contribute. Model normal, duplicate, outage and idle volumes; set justified retention, budgets and anomaly review. Do not invent prices without region, date and usage assumptions. |
| 11 | HITL | MISSING | L3: “pay the passenger an interim compensation automatically”; L27: “emails finance a CSV” | No pre-payment review path for ambiguous eligibility, unknown payment outcome or exceptional compensation is described. A next-day finance email is not a reviewer workflow. Add an authenticated review inbox with ownership, SLA, decision evidence, auditable authorization and idempotent resolution. A human resolving UNKNOWN must first reconcile with the provider, not trigger another blind payment. |
| 12 | AI use | MISSING | L34: “tested manually with five scans in dev” | The proposal includes no prompt/output provenance, independent review or rejected-AI-output record. This is missing review evidence, not an assertion that the proposing team used AI. Require the course's AI-use disclosure when applicable, review the design and code against these acceptance cases, and record human approval or rejection. |

No row is marked OK simply because an AWS service is present. All twelve rows have a specific finding or an explicitly identified evidence gap.

## 2. Three changes required before production

### 1. Make compensation a durable, idempotent business state transition

**Scenario:** the provider accepts a payment, but its response is lost. The Lambda fails, the queue redelivers the scan, and another POST pays the passenger again. A different scan_id for the same delay can also claim compensation twice.

**Required change:** define entitlement identity from the agreed business contract, not a transport delivery id. Commit the conditional entitlement state and payment intent atomically. A payment worker uses the same provider idempotency key across retries. Persist the provider reference, reconcile timeouts as UNKNOWN, and replay safely without inventing a second entitlement. Apply event-time/version guards before creating intent. Use Decimal with approved currency-specific rounding and caps.

**Who notices:** payment-uncertainty monitoring and the reconciliation owner, before money is retried; finance receives confirmed and exception states separately.

**Proof:** concurrent duplicate and different-scan/same-entitlement tests; crash tests before/after every durable write and provider call; response-loss reconciliation test; currency boundary tests; no duplicate payout under the provider's documented idempotency guarantees. If the provider does not support idempotency or status lookup, automatic retry of an ambiguous payout is not safe and must stop for review.

### 2. Bound failures and make every unresolved event actionable

**Scenario:** PSS stalls on an early scan. The function exhausts its 60-second budget; the whole batch retries, including scans whose payments already succeeded. A malformed scan repeatedly returns without any explicit DLQ or owner.

**Required change:** explicit connection/read/deadline budgets, failure classification, partial batch failure handling, queue visibility sized to the execution/retry budget, finite receives before DLQ, durable archive and an incident trail. Preserve per-entity safety on failure, including when an event is later redriven. Add structured PII-free logs, queue-age/DLQ/UNKNOWN outcome alerts and named runbooks. Route ambiguous business outcomes to human review.

**Who notices:** the named on-call responder from verified alerts, not someone who happens to look at a dashboard; a reviewer owns business exceptions.

**Proof:** controlled PSS timeout, poison event, mixed-success batch and redrive drills, with one disposition for each failed event. Measure the budget rather than treating a dependency p99 as a hard upper bound.

### 3. Establish a reviewed, isolated delivery and reconciliation boundary

**Scenario:** a console change to a shared role or hard-coded cap affects production while testing in the same account. Passenger details enter never-expiring logs, and the nightly CSV reports an intended payment as if it settled.

**Required change:** versioned SAM infrastructure/rules, isolated environments, CI tests and human approval, separate scoped roles, authenticated producer authorization, protected secrets, PII minimization/retention, a dated volume-based cost model and budgets. Reconcile intent → provider confirmation → actual settlement; name the exception owner and reviewer.

**Who notices:** deployment reviewers and access controls prevent unsafe releases; privacy/security monitoring and the finance reconciliation owner detect residual exceptions.

**Proof:** infrastructure diff and least-privilege negative tests, no-PII log checks, rule-version audit, provider/bank reconciliation cases, access review, and a cost estimate for normal/idle/outage volumes. No changes are made to actual IAM or payment systems in this assessment.

## 3. One diagram correction: replace the direct payment hop

The corrected boundary is compensate → payment provider (original diagram L13). Existing upstream ingestion and booking lookups are unchanged in this diagram. Their ordering, timeout and authentication findings still need remediation; this diagram does not claim to solve them.

```mermaid
flowchart LR
    C[Lambda: compensate] -->|Conditional atomic state and payment intent| D[(DynamoDB compensation ledger and outbox)]
    D -->|Durable delivery; repeats allowed| W[Payment worker]
    W -->|POST with stable entitlement idempotency key| P[Payment provider]
    P -->|Confirmed reference or uncertain result| W
    W -->|Persist CONFIRMED or UNKNOWN| D
    D -->|UNKNOWN: reconcile before retry| R[Reconciliation and human review]
    R -->|Authorized disposition with audit| D
```

The outbox is not an exactly-once network. Its durable delivery mechanism, retry policy and provider idempotency/status guarantees must be specified and tested. A database transaction alone does not atomically commit an external payment.

## 4. AI-use disclosure and review boundary

The task prompt supplied to the assistant was: “wanted to complete all labs in this.” The participant then selected “Local work only” when asked about live AWS work. The assistant read the local LABS.md, this architecture and the twelve-row checklist; no production data or credentials were needed for this review.

This file was drafted with an assistant. Findings are grounded in the quoted design, not account inspection. Participant acceptance and any actual rejection of an assistant finding are **PENDING**; no human decision is invented.

Assistant self-review rejected these overly broad conclusions before submission:

1. “FIFO would solve duplicate compensation.” It only addresses a narrower transport-ordering concern; producer-time disorder, distinct scans for one entitlement and uncertain external payments still require business-state/idempotency controls.
2. “There is no authentication at all.” The proposal explicitly states API key auth. The defensible finding is that authenticated caller identity, authorization, rotation and anti-replay guarantees are insufficiently specified, not that the text mentions no credential.
3. “Ten p99 calls guarantee a forty-second batch.” Percentiles do not compose into a guaranteed end-to-end bound. Forty seconds is only an illustrative serial budget calculation; explicit deadlines and measurements are needed.

Before submitting, the participant should independently verify the findings and record one assistant finding they personally accepted, amended or rejected, with a reason. Assistant self-review is not a substitute for that human step.
