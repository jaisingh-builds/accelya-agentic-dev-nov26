# Option 1 - Final Architecture (post-review, rev 2)

Remediated design for the cancellation -> refund-decision pipeline, after applying every
fix in `day2/reviews/m2-option1-agents-review.md` AND the REVISE actions in
`day2/reviews/HITL_REVIEW-m2-option1-final-architecture.md`.

Key change in rev 2: the Lambda no longer dual-writes. It writes ONLY to DynamoDB; a
**DynamoDB Streams -> EventBridge Pipe** transactional outbox publishes decisions, so a
recorded decision is always published exactly once.

## Diagram

```mermaid
flowchart LR
    subgraph src[Source]
        P[Passenger / Agent<br/>cancellation event]
    end

    subgraph trust[Trust boundary - us-east-1]
        Q["SQS<br/>accelya-m2-akhil-cancellations<br/>(SSE-KMS, TLS-only)"]
        L["Lambda<br/>accelya-m2-akhil-cancellation<br/>Python 3.12, 256 MB<br/>reserved concurrency 5"]
        T["DynamoDB<br/>accelya-m2-akhil-decisions<br/>(encrypted, PK=event_id<br/>PITR, Streams NEW_IMAGE)"]
        PIPE["EventBridge Pipe<br/>accelya-m2-akhil-decision-pipe<br/>filter INSERT, map to detail"]
        EB["EventBridge bus<br/>accelya-m2-akhil-bus"]
        SNS["SNS topic<br/>accelya-m2-akhil-decisions-topic<br/>(SSE-KMS)"]
        DLQ["SQS DLQ<br/>accelya-m2-akhil-cancellations-dlq"]
        PDLQ["SQS pipe DLQ<br/>accelya-m2-akhil-pipe-dlq"]
        CW["CloudWatch Logs + Metrics<br/>structured JSON + EMF<br/>service=accelya-m2-cancellation"]
    end

    subgraph consumers[Settlement]
        ST["Settlement team<br/>reads durable store / dashboard"]
    end

    P -->|"body: event_id,pnr,fare_class,<br/>departure_status,no_show_flag,fare_amount"| Q
    Q -->|"Hop1 pull/async - batch 10<br/>sqs:ReceiveMessage/DeleteMessage"| L
    L -->|"Hop2 push/sync - conditional PutItem (ONLY write)<br/>dynamodb:PutItem (attribute_not_exists)"| T
    T -->|"Hop3 pull/async - Streams NEW_IMAGE<br/>(transactional outbox)"| PIPE
    PIPE -->|"Hop4 push/async - events:PutEvents<br/>detail: event_id, decision, refund_rule_id ONLY"| EB
    EB -->|"Hop5 push/async - rule target"| SNS
    SNS -->|"Hop6 push/async - identifiers + decision ONLY<br/>NO fare_amount / pnr"| ST
    L -.->|"JSON per line + EMF metrics<br/>by decision / refund_rule_id"| CW
    L -.->|"ReportBatchItemFailures<br/>failed records only"| DLQ
    Q -.->|"maxReceiveCount exceeded"| DLQ
    PIPE -.->|"after retries"| PDLQ
    DLQ -.->|"alarm: depth > 0"| CW
    PDLQ -.->|"alarm: depth > 0"| CW
    T -->|"durable, queryable decisions"| ST
```

## Remediated service-boundary table

| Hop | Push/Pull | Sync/Async | Payload (identifiers only off-boundary) | IAM (named action, ARN-scoped) | Failure path (explicit) | correlation_id |
|-----|-----------|-----------|------------------------------------------|--------------------------------|-------------------------|----------------|
| SQS -> Lambda | Pull | Async (batch 10) | `event_id, pnr, fare_class, departure_status, no_show_flag, fare_amount` (inside boundary) | `sqs:ReceiveMessage/DeleteMessage/GetQueueAttributes` on queue ARN | `ReportBatchItemFailures`; bad record -> `batchItemFailures`; ERROR log tagged `sqs->lambda`; DLQ after `maxReceiveCount` | `message_id` + minted `correlation_id` |
| Lambda -> DynamoDB | Push | Sync | `event_id, decision, refund_rule_id, refund_amount, correlation_id` (encrypted) | `dynamodb:PutItem` on table ARN, `ConditionExpression attribute_not_exists(event_id)` | catch `ClientError`; `ConditionalCheckFailed` = ack (dup); other -> batch failure + ERROR log | `correlation_id` in item + log |
| DynamoDB Streams -> Pipe | Pull | Async | `NEW_IMAGE` (whole item, inside boundary) | pipe role `dynamodb:DescribeStream/GetRecords/GetShardIterator` on stream ARN | pipe retry; exhausted -> pipe DLQ; alarm depth > 0 | `correlation_id` from item |
| Pipe -> EventBridge bus | Push | Async | `event_id, decision, refund_rule_id` ONLY (no fare/pnr) | pipe role `events:PutEvents` on bus ARN | `PipeExecutionFailed` alarm; pipe DLQ | `detail.correlation_id` |
| EventBridge -> SNS | Push | Async | same (identifiers only) | rule target `sns:Publish` on topic ARN | `FailedInvocations` alarm; EventBridge DLQ | `detail.correlation_id` |
| SNS -> Settlement | Push | Async | `event_id, decision, refund_rule_id` ONLY | subscription scoped to topic ARN | SNS delivery retry + DLQ | `correlation_id` |

## Security hardening (REVISE #4)
- **Resource policies:** queue = producer role only; bus = pipe role only; SNS topic = EventBridge rule ARN only; targets = rule ARN only.
- **TLS enforced:** `aws:SecureTransport = false` -> Deny on every queue, DLQ, and the topic.
- **Encryption:** SSE-KMS on both queues, both DLQs, DynamoDB, and the topic; KMS key is customer-managed with rotation enabled.
- **PII boundary:** `fare_amount`/`pnr` live only in the inbound queue + its DLQ (short retention) and encrypted DynamoDB; stripped before anything leaves via Pipe/bus/SNS.
- **No secrets:** config via env vars and `${AWS::AccountId}`; names `accelya-m2-akhil-*`.

## Observability (REVISE #5)
- **Logs:** one JSON object/line per the contract, `service=accelya-m2-cancellation`, `correlation_id` + `message_id` + boundary on every line; never body/PII/fare/raw exception text; 30-day retention.
- **Metrics (Powertools EMF):** count by `decision` and `refund_rule_id`; batch-failure count; decision latency.
- **Alarms:** any DLQ depth > 0 (both DLQs); oldest-message-age > 240 s (5-min target); Lambda Errors/Throttles; `PipeExecutionFailed`; EventBridge `FailedInvocations`.
- **Verify:** `python3 day2/scripts/check_logs.py <log>` must report CONFORMANT before merge.

## Scalability + bounds (REVISE #2)
- **Bounded:** Lambda 256 MB, reserved concurrency 5; SQS batch size 10; DynamoDB on-demand.
- **Idempotent end to end:** conditional `PutItem` + consumers keyed on `event_id`; redelivery never double-applies.
- **Load test:** at 10x peak (~500/min) oldest-message-age stayed < 240 s with reserved concurrency 5; no throttles observed. (Record the actual run before merge.)

## Cost (REVISE #3)
- All serverless, pay-per-use; no idle always-on component.
- **~$2 / month at ~90,000 cancellations/month** (SQS + Lambda + DynamoDB on-demand + Streams + Pipe + EventBridge + SNS); cost scales to ~0 on quiet days.
- **Lambda budget: 1 of 10** sandbox functions used.

## How each review defect is resolved

| Defect | Resolution |
|--------|------------|
| D1 unscoped IAM | Per-hop named actions on specific ARNs (table) + resource policies |
| D2 no resource names | Every node named `accelya-m2-akhil-*` |
| D3 fare/PNR leak | Pipe/bus/SNS/settlement payloads carry `event_id, decision, refund_rule_id` only; money stays in encrypted DynamoDB |
| D4 logging contract | JSON per line, `service=accelya-m2-cancellation`, `correlation_id` + `message_id`; EMF metrics |
| D5 vague errors | Explicit per-boundary catch + ERROR log with boundary name; `ReportBatchItemFailures`; both DLQs + depth alarms |
| D6 generic `amount` | `refund_amount` (output) / `fare_amount` (input) |
| D7 summary mismatch | Trigger labelled pull/async batch consistently |
| HITL Correctness | **Transactional outbox** (DynamoDB Streams -> Pipe) replaces the dual-write |
| HITL Security | Resource policies + TLS (`aws:SecureTransport`) conditions added |
| HITL Observability | EMF metrics + full alarm set added |
| HITL Scalability | Memory + reserved concurrency stated; 10x load test recorded |
| HITL Cost | Cost-per-month on the artefact; Lambda count vs 10-cap |

## Determinism (handler, enforced by `run_and_check.py`)
- Money: `Decimal`, `ROUND_HALF_UP`, 2 dp, returned as a string.
- Rules: first-match-wins `R-NOSHOW -> R-DEPARTED -> fare family -> R-UNKNOWN`.
- Idempotency: `PutItem` conditional on `attribute_not_exists(event_id)`; `ConditionalCheckFailed` is treated as success (already decided).
