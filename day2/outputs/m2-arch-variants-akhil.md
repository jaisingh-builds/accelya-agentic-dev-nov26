# Architecture options (3) - akhil

_model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | tokens in/out: 576/1706_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: ~2,000 cancellations/day on average, with bursts up to ~50/minute after a flight
disruption or schedule change; occasional duplicate/redelivered events from SQS at-least-once.
Ordering: Strict global ordering is not required. Decisions are independent per event, so a
standard (non-FIFO) queue is fine. Per-PNR correctness depends on idempotency/duplicate
handling (same event may be redelivered), not on message order.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- Do not initiate actual refunds or payment transactions - only decide eligibility and amount.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Three Architecture Options for Airline Settlement Platform

---

## OPTION 1: SQS → Lambda → DynamoDB → EventBridge → SNS

**Summary:** Synchronous Lambda processing with DynamoDB state, EventBridge for audit trail and settlement team notifications.

**Services in order:**
SQS → Lambda (Refund Decision) → DynamoDB (PNR State) → EventBridge → SNS → Settlement Dashboard (CloudWatch Logs)

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|-----------|---------------|----------|--------------|-----------------|
| SQS → Lambda | Pull | Async | `{event_id, pnr, fare_class, …}` | Lambda exec role | DLQ after 3 retries | event_id in msg attr |
| Lambda → DynamoDB | Push | Sync | `{pnr, decision, amount, timestamp}` | Lambda exec role | Lambda retry, then DLQ | event_id in item |
| Lambda → EventBridge | Push | Async | `{detail: {pnr, decision, …}}` | Lambda exec role | EventBridge retry policy | detail.event_id |
| EventBridge → SNS | Push | Async | Same as above | EventBridge role | SNS DLQ | detail.event_id |
| SNS → Settlement Team | Push | Async | Email/SMS + JSON | SNS role | Manual escalation | detail.event_id |

**Risks:**
1. **Lambda timeout under 50/min burst:** Refund decision logic may exceed 15-min timeout if downstream API calls (fare rules, PNR validation) are slow; no built-in backpressure.
2. **DynamoDB hot partition on PNR:** High-volume cancellations for same PNR (e.g., group booking) cause throttling; requires careful partition key design and on-demand billing.

**Cost driver:** Lambda invocations + DynamoDB write capacity.

---

## OPTION 2: SQS → Step Functions → Lambda → RDS → SQS (Settlement Queue)

**Summary:** Orchestrated workflow with Step Functions for complex refund rules, RDS for transactional consistency, separate settlement queue for audit.

**Services in order:**
SQS → Step Functions → Lambda (Rule Engine) → RDS (PostgreSQL) → SQS (Settlement) → Lambda (Audit Logger) → S3

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|-----------|---------------|----------|--------------|-----------------|
| SQS → Step Functions | Pull | Async | `{event_id, pnr, ticket_number, …}` | Step Fn role | Exponential backoff, DLQ | event_id in input |
| Step Fn → Lambda | Push | Sync | Same as above | Step Fn role | Step Fn retry + catch | event_id in context |
| Lambda → RDS | Push | Sync | `{pnr, decision, refund_amt, …}` | Lambda exec role | RDS transaction rollback | event_id in query |
| RDS → SQS (Settlement) | Push | Async | `{pnr, decision, amount, …}` | Lambda exec role | Lambda retry, DLQ | event_id in msg attr |
| SQS → Lambda (Audit) | Pull | Async | Same as above | Lambda exec role | DLQ after 3 retries | event_id in msg attr |
| Lambda → S3 | Push | Async | JSON lines (batch) | Lambda exec role | S3 retry, CloudWatch alarm | event_id in object key |

**Risks:**
1. **RDS connection pool exhaustion:** 50/min burst × multiple Lambda concurrency may exhaust RDS max connections; requires RDS Proxy overhead and cost.
2. **Step Functions state machine complexity:** Nested retries and error handling across 3+ Lambda invocations increase debugging difficulty and state bloat; long-running executions consume Step Fn history storage.

**Cost driver:** Step Functions state transitions + RDS Proxy + RDS compute.

---

## OPTION 3: SQS → Lambda (Batch) → DynamoDB Streams → Lambda (Async Processor) → SNS + S3

**Summary:** Batch Lambda processing with DynamoDB Streams for event sourcing, decoupled async settlement notifications.

**Services in order:**
SQS → Lambda (Batch Processor) → DynamoDB (Events Table) → DynamoDB Streams → Lambda (Settlement Processor) → SNS + S3

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|-----------|---------------|----------|--------------|-----------------|
| SQS → Lambda | Pull | Async | Batch of 25 events | Lambda exec role | Partial batch failure, DLQ | event_id in each record |
| Lambda → DynamoDB | Push | Sync | `{pk: event_id, pnr, decision, …}` | Lambda exec role | Lambda retry, DLQ | event_id as PK |
| DynamoDB Streams → Lambda | Pull | Async | Stream record (NEW_IMAGE) | Lambda exec role | Lambda retry, DLQ | event_id in stream record |
| Lambda → SNS | Push | Async | `{pnr, decision, amount, …}` | Lambda exec role | SNS retry, DLQ | event_id in msg attr |
| Lambda → S3 | Push | Async | Parquet (hourly partition) | Lambda exec role | S3 retry, CloudWatch alarm | event_id in object metadata |

**Risks:**
1. **DynamoDB Streams latency:** Stream records arrive 100–200ms after write; settlement team sees delayed decisions; requires clear SLA communication.
2. **Duplicate handling complexity:** Redelivered SQS events must be idempotent; requires event_id deduplication in DynamoDB or application logic; missing dedup causes duplicate refund decisions.

**Cost driver:** DynamoDB on-demand + Streams read capacity + Lambda concurrent executions.

---

## Comparison Table

| Aspect | Option 1 | Option 2 | Option 3 |
|--------|----------|----------|----------|
| **Latency** | ~500ms | ~2s (Step Fn overhead) | ~1s (Streams delay) |
| **Complexity** | Low | High | Medium |
| **Duplicate Handling** | App-level dedup | RDS transaction | Stream dedup logic |
| **Scalability** | DynamoDB throttle risk | RDS connection limit | Streams throughput limit |
| **Cost (2k/day avg)** | ~$50/mo | ~$200/mo | ~$80/mo |
| **Settlement Audit Trail** | EventBridge + SNS | RDS + SQS | DynamoDB Streams + S3 |
| **Best For** | Simple rules, high throughput | Complex rules, strong consistency | Event sourcing, compliance |
