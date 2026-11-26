# Cancellation refund decisions — Option 1, revised (best-practice design)

_Author: Claude Code (Opus 5.5), revising Bedrock's Option 1 in `day2/outputs/m2-arch-variants-dc-dc.md` after a critical review. Design only — not deployed, not load-tested. Needs human review with `docs/HITL_REVIEW_TEMPLATE.md`._

## 1. Requirement recap

- A ticket cancellation event (`event_id`, `pnr`, `ticket_number`, `fare_class`, `departure_status`, `no_show_flag`, `fare_amount`) gets a refund decision: **APPROVE / REJECT / MANUAL_REVIEW**.
- The settlement team must see **every** decision.
- Volume: 2,000/day today, sized for **60,000/day**, peaks of 50/minute after a flight disruption.
- **Order matters per `pnr`**, not across PNRs.
- Non-goals: no Kinesis, MSK, EC2; no refund payout; never log passenger names, emails or fare amounts.

## 2. What changed from Bedrock's Option 1

| # | Gap in the original | Fix in this design |
|---|---|---|
| 1 | Conditional write *rejects* out-of-order events instead of ordering them | SQS **FIFO** queue, `MessageGroupId = pnr`, in front of the decision Lambda; per-PNR `sequence` in the event contract |
| 2 | Duplicate deliveries can produce two refunds / two settlement messages | Conditional `TransactWriteItems` keyed on `event_id`; settlement message dedup id = `event_id`; consumer must be idempotent |
| 3 | Anyone who can `PutEvents` can trigger a refund | Bus resource policy limited to the producer role; rule matches exact `source`; schema validation; refund sanity limits |
| 4 | DLQs and stream retries named but not configured | Explicit DLQs per hop, `maxReceiveCount`, partial batch failure, alarms |
| 5 | "Settlement sees every decision" = an SQS queue | DynamoDB decision table is the record of truth + **settlement read API** (IAM-authorised) + settlement FIFO feed |
| 6 | MANUAL_REVIEW had no workflow | Sparse review index, review API, review SLA alarm, original and final decision both kept |
| 7–8 | Wrong IAM model; Streams hop labelled push | Resource policies vs execution roles made explicit; every hop answered with the six questions |
| 9 | Streams preserve order per item only, so settlement could see a PNR out of order | Streams removed; the decision Lambda publishes to a **settlement FIFO** in PNR order |
| 10 | PII/fare data unprotected | Customer-managed KMS key on queues, table, rules bucket; `data-classification` tags; no fare amounts in logs |
| 11 | No decision logic, rules or money handling | Rules as data in a versioned S3 object; `rule_id` + `rule_version` stored; `Decimal` ROUND_HALF_UP |
| 12 | Settlement coupled to table schema (`NEW_IMAGE`) | Versioned settlement event contract (`schema_version`) |
| 13–14 | Wrong hot-partition risk and cost driver | Corrected risks; costed at 60K/day below |
| 15 | Stale `departure_status` in the event | Event carries `status_as_of`; stale or conflicting status → MANUAL_REVIEW |
| 16–17 | No SLA, PITR, replay, metrics | 2-minute decision SLA, PITR, EventBridge archive + replay, EMF metrics, alarms |

**Why Streams were dropped:** with a FIFO input queue, the decision Lambda already handles each PNR's events one at a time, in order. Publishing to settlement from the same Lambda keeps that order. A Streams-based notifier would reintroduce out-of-order delivery across items and add a second Lambda.

## 3. Architecture

```
Cancellation source (producer role)
   │ PutEvents (bus policy: producer role only)
   ▼
EventBridge bus  accelya-m2-dc-cancellations   ── archive (replay) ─┐
   │ rule: source = "accelya.cancellations", detail-type = "TicketCancelled"
   ▼                                                    target DLQ (SQS std)
SQS FIFO  accelya-m2-dc-cancellations.fifo   (group = pnr)  ── DLQ .fifo (maxReceiveCount 5)
   │ event source mapping, batch 10, ReportBatchItemFailures
   ▼
Lambda  accelya-m2-dc-refund-decider   (reserved concurrency 20)
   ├─ reads rules.json (S3, versioned, cached per container)
   ├─ TransactWriteItems → DynamoDB  accelya-m2-dc-refund-decisions  (KMS, PITR)
   │                           ├─ GSI1 settlement_date + decided_at  (settlement queries)
   │                           └─ GSI2 review_status (sparse: PENDING only)
   └─ SendMessage → SQS FIFO  accelya-m2-dc-settlement.fifo  (group = pnr, dedup = event_id)
                                                     │
                                                     ▼  settlement system (idempotent consumer)

Settlement team ── HTTP API (IAM auth) ──► Lambda accelya-m2-dc-settlement-api
                                              ├─ GET  /decisions?settlement_date=…   (GSI1)
                                              ├─ GET  /reviews                        (GSI2)
                                              └─ POST /reviews/{event_id}  final APPROVE/REJECT
```

**Lambdas: 2** (course limit 10). No servers, no Kinesis, no MSK.

## 4. Contracts

### 4.1 Cancellation event (input, `schema_version: 1`)

```json
{
  "source": "accelya.cancellations",
  "detail-type": "TicketCancelled",
  "detail": {
    "schema_version": 1,
    "event_id": "evt-1002",
    "pnr": "LM4K8D",
    "sequence": 3,
    "ticket_number": "0981234567890",
    "airline_code": "AI",
    "fare_class": "K",
    "departure_status": "scheduled",
    "status_as_of": "2026-11-25T09:14:00Z",
    "no_show_flag": false,
    "fare_amount": "4120.00",
    "currency": "INR",
    "cancelled_at": "2026-11-25T09:15:02Z"
  }
}
```

- `sequence`: per-PNR counter set by the producer. It is what makes "order per PNR" checkable.
- Money is a **string**, parsed to `Decimal`. Never float.
- Unknown `schema_version` → MANUAL_REVIEW (reason `UNSUPPORTED_SCHEMA`).

### 4.2 Settlement event (output, `schema_version: 1`)

`event_id`, `pnr`, `sequence`, `ticket_number`, `airline_code`, `decision`, `refund_amount`, `currency`, `rule_id`, `rule_version`, `decided_at`, `settlement_date`, `status` (`FINAL` / `PENDING_REVIEW`), `correlation_id`.

Settlement needs `refund_amount`, so it is in the message (queue is KMS-encrypted) but **never in logs**.

## 5. Decision logic

- **Pure function** `decide_refund(event, rules) -> Decision` — no AWS calls, fully unit-testable.
- **Rules as data**: `s3://accelya-m2-dc-config-<acct>/rules/refund-rules.json`, bucket versioned and KMS-encrypted. The S3 `VersionId` is stored as `rule_version` on every decision, so any refund can be explained later.

  ```json
  { "rules": [
      { "rule_id": "R-FLEX",  "fare_classes": ["Y","B"], "refund_pct": "100" },
      { "rule_id": "R-SAVER", "fare_classes": ["M","K"], "refund_pct": "75"  },
      { "rule_id": "R-PROMO", "fare_classes": ["V","L"], "refund_pct": "0"   } ],
    "no_show": { "rule_id": "R-NOSHOW", "decision": "REJECT" },
    "manual_review_above": "250000.00" }
  ```
- `refund_amount = (fare_amount × refund_pct / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)` — e.g. 4120.00 × 75% = **3090.00** (matches the prompt example).
- **Guardrails**: refund never negative, never more than `fare_amount`.
- **Goes to MANUAL_REVIEW, never throws**:
  - unknown `fare_class`
  - `departure_status` vs `no_show_flag` conflict
  - `status_as_of` older than 30 minutes
  - refund above `manual_review_above`
  - `sequence` lower than the last one seen for the PNR (stale event)
  - unsupported schema
- **Only infrastructure errors raise** (DynamoDB throttling, S3 unavailable, KMS), so only those are retried.

## 6. Ordering and idempotency

| Concern | Mechanism |
|---|---|
| Order per PNR | FIFO `MessageGroupId = pnr`: Lambda never processes two events of the same PNR at the same time, and processes them in arrival order |
| Order across PNRs | Not required; groups process in parallel, which is what lets the peak scale |
| Duplicate event | `TransactWriteItems`: `Put` decision with `attribute_not_exists(SK)` + `Update` PNR state with `last_sequence < :seq`. Duplicate → `ConditionalCheckFailed` on the decision → treat as already done |
| Stale/out-of-order event | State check fails on `sequence` → decision stored as MANUAL_REVIEW, reason `STALE_SEQUENCE` |
| Crash between DB write and settlement send | Input message is not deleted, so it is redelivered → write finds the existing decision → **re-sends** it to settlement (dedup id = `event_id`; settlement consumer also dedups on `event_id`) |
| Poison message blocking a PNR | Business problems never throw (→ MANUAL_REVIEW). Infrastructure failures retry up to 5 times, then go to the FIFO DLQ with an alarm. Later events of that PNR continue; the redriven event is then caught by the `sequence` check |

**DynamoDB items** (table `accelya-m2-dc-refund-decisions`):

| PK | SK | Purpose |
|---|---|---|
| `PNR#LM4K8D` | `EVT#evt-1002` | Decision record (all fields of §4.2 + `review_reason`, `reviewed_by`, `reviewed_at`, `original_decision`) |
| `PNR#LM4K8D` | `STATE` | `last_sequence` for the PNR |

- **GSI1**: `settlement_date` / `decided_at`.
- **GSI2** (sparse): `review_status = PENDING` / `decided_at`.

## 7. Every hop — six service-boundary answers

| Hop | Push / pull | Sync / async | Payload | Who is authorised (role or resource policy) | Failure path | correlation_id |
|---|---|---|---|---|---|---|
| Source → EventBridge | Push | Sync (`PutEvents`) | Cancellation event v1 | Producer role: `events:PutEvents` on the bus ARN; bus **resource policy** allows only that role | Producer retries entries in `FailedEntryCount`; EventBridge archive keeps every accepted event | `event_id` in `detail` |
| EventBridge → SQS FIFO | Push | Async | `detail` as message body; group = `$.detail.pnr` | Queue **resource policy**: `sqs:SendMessage` for `events.amazonaws.com` with `aws:SourceArn` = rule ARN | EventBridge retries up to 24 h, then rule-target DLQ (SQS standard) + alarm | `event_id` in body |
| SQS FIFO → Lambda decider | **Pull** (event source mapping polls) | Async | Batch ≤ 10, `ReportBatchItemFailures` | Decider role: `sqs:ReceiveMessage`, `DeleteMessage`, `GetQueueAttributes` on the queue ARN; `kms:Decrypt` on the key | Visibility timeout 6× function timeout; `maxReceiveCount` 5 → FIFO DLQ + alarm | Read from body; Powertools Logger appends it to every log line |
| Lambda → S3 (rules) | Pull | Sync | `refund-rules.json` + `VersionId` | `s3:GetObject` on that one key; `kms:Decrypt` | Cold-start load fails → raise → message retried; cached copy used while warm | Logged with `rule_version` |
| Lambda → DynamoDB | Push | Sync | `TransactWriteItems` (decision Put + state Update) | `dynamodb:PutItem`, `UpdateItem`, `ConditionCheckItem` on the table ARN only | `ConditionalCheckFailed` → idempotent/stale path (no retry); throttling → SDK retries, then record fails → SQS retry | Stored as `correlation_id` attribute |
| Lambda → SQS FIFO settlement | Push | Sync (`SendMessage`) | Settlement event v1; group = `pnr`, dedup = `event_id` | `sqs:SendMessage` on the settlement queue ARN; `kms:GenerateDataKey` | Raise → input message retried → re-send (deduplicated) | Message attribute `correlation_id` |
| Settlement team → HTTP API → Lambda | Push | Sync | `GET /decisions`, `GET /reviews`, `POST /reviews/{event_id}` | API route **IAM authoriser** (finance/review roles only); Lambda **resource policy** for API Gateway | 4xx/5xx to caller; review update is conditional on `review_status = PENDING` (no double review) | `X-Correlation-Id` header, else API request id |
| Settlement-api Lambda → DynamoDB | Pull (Query) / Push (Update) | Sync | Query GSI1/GSI2; conditional `UpdateItem` for reviews | `dynamodb:Query` on the two GSI ARNs, `UpdateItem` on the table ARN | Conditional failure → 409 Conflict | Logged |

**No IAM statement uses `"Action": "*"` or `"Resource": "*"`.** Each Lambda writes logs only to its own log group (no `AWSLambdaBasicExecutionRole`).

## 8. Security

- **Source authenticity:**
  - Bus resource policy allows only the producer role.
  - Rule matches the exact `source` and `detail-type`.
  - JSON-schema validation in the Lambda.
  - Refund guardrails (≤ fare, review threshold).
- **Encryption:** one customer-managed KMS key `alias/accelya-m2-dc-refunds` for both SQS queues and their DLQs, the DynamoDB table, the rules bucket and the EventBridge archive. Key policy limited to the two Lambda roles, the producer role and admins.
- **Classification tags** on every resource: `data-classification=highly-confidential`, `contains-pii=true`.
- **Least data:** passenger names and emails are not in the contract at all. `fare_amount` and `refund_amount` live only in encrypted stores and messages.
- **Logs:** follow `docs/LOGGING_CONTRACT.md`. Only identifiers, decision, `rule_id`, counts and timings — never amounts, payloads or raw exception text. Log groups have 30-day retention.

## 9. Observability

- **Logs:** Powertools Logger with the contract keys `ts, level, service, correlation_id, boundary, message` (+ `error_type` on errors). Check with `python3 day2/scripts/check_logs.py`.
- **EMF metrics** (namespace `Accelya/Refunds`):
  - `Decisions` (dimension `decision`)
  - `ManualReview` (dimension `review_reason`)
  - `StaleEvents`
  - `DecisionLatencyMs` (cancelled_at → decided_at)
  - `RefundAmountBucket` (counts only, no amounts)
- **Alarms:**

  | Alarm | Condition |
  |---|---|
  | Any DLQ | Depth > 0 |
  | Input FIFO | `ApproximateAgeOfOldestMessage` > 120 s (SLA) |
  | Lambda | Errors > 1% |
  | Lambda | Throttles > 0 |
  | MANUAL_REVIEW backlog | Oldest PENDING > 4 h (review SLA) |
  | MANUAL_REVIEW rate | > 10% |

- **Dashboard:** decisions per hour by outcome, review backlog, latency p95, DLQ depth.

## 10. Resilience and operations

- **SLA:** decision visible to settlement within **2 minutes** of `PutEvents`, measured by `DecisionLatencyMs`.
- **Peak:** 50/minute is about 1/second. FIFO with many PNR groups plus reserved concurrency of 20 gives ample headroom, and reserved concurrency stops a disruption burst from starving other functions.
- **Data:** PITR on the table; decisions kept 7 years (or per finance policy); TTL only on `STATE` items older than 1 year.
- **Replay:** EventBridge archive (KMS, 90 days) lets you re-decide a time window after a rules fix. Replayed events hit the idempotency checks, so only intentionally re-keyed runs produce new decisions.
- **DLQ redrive:** documented runbook — fix the cause, redrive with SQS redrive-to-source, confirm with `correlation_id`.
- **Tests:**
  - unit tests on `decide_refund()`: each rule, rounding, guardrails, every MANUAL_REVIEW reason
  - integration test: duplicate event, out-of-order `sequence`, crash between write and send
  - load test: 60K events/day plus a 50/minute burst for 30 minutes

## 11. Cost at 60,000 cancellations/day (1.8M/month)

us-east-1 list prices, free tier excluded; Lambda 256 MB, ~200 ms.

| Item | Calculation | $/month |
|---|---|---|
| EventBridge | 1.8M events (archive storage negligible at ~2 KB/event) | 1.80 |
| SQS FIFO input | 3 requests × 1.8M × $0.50/M | 2.70 |
| Lambda decider | 1.8M requests + 90K GB-s | 1.86 |
| DynamoDB transactions | (2 items, transactional = 2×) ≈ 6 WRU × 1.8M × $0.625/M | 6.75 |
| DynamoDB GSI writes + storage | GSI1 every item, GSI2 sparse; ~5 GB | 3.45 |
| SQS FIFO settlement | send + receive + delete × 1.8M × $0.50/M | 2.70 |
| KMS | 1 key + requests (SQS data-key reuse 5 min) | ~2.00 |
| CloudWatch Logs + EMF metrics + 7 alarms | 1.8 GB logs, ~8 metrics, 7 alarms | ~4.00 |
| HTTP API + settlement-api Lambda | a few thousand finance queries | ~0.10 |
| **Total** | | **≈ $25/month** (~$0.014 per 1,000 decisions) |

About $10 more than the original Option 1 (≈ $15). That buys ordering, idempotency, encryption, alarms and a settlement view — and it is still far cheaper than Options 2 and 3.

## 12. Risks that remain

1. **Producer must supply `sequence`.** Without it, ordering can only be "arrival order", and a duplicate with a new `event_id` cannot be detected. This is a contract negotiation with the cancellation source.
2. **One hot PNR blocks only itself.** FIFO groups serialise per PNR, so a PNR stuck in retries delays only that PNR's later events, by up to 5 × visibility timeout. That is acceptable and alarmed through the queue age.

## 13. Self-assessment against the HITL rubric (draft — human reviewer decides)

| Dim | Score | Why |
|---|---|---|
| Correctness | 2 | Meets every requirement incl. ordering and settlement view; edge cases specified but not yet tested |
| Security | 3 | ARN-scoped named actions, resource policies with `aws:SourceArn`, KMS CMK, PII tags, source restricted |
| Observability | 3 | Powertools + logging contract + correlation_id + EMF + classified errors + alarms |
| Scalability | 2 | Idempotent, bounded, ordered per PNR, parallel across PNRs; 10× load test still to run |
| Cost | 3 | Pay-per-use, no fixed floor, cost per 1,000 decisions measurable from the `Decisions` metric |
| **Total** | **13/15** | **PASS** once the human review agrees; Correctness and Scalability reach 3 after the tests in §10 |
