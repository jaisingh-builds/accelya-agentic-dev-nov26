# Architecture options (3) - trainer

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 566/2048_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount,Utilisation_date) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day, peaks of 50/minute after a flight disruption>
Ordering: as per Ticket
Cost: Justify the cost

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- refund Fare should be less than orinal fare
- Cancelled ticket should not be Utilised
- If Utilisation date and cancel date difference is less than 2 days then refund only 50% of fare and Full taxes
- If Utilisation date and cancel date is same then no afre is refunded only taxes will be refunded 


## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Architecture Options for Airline Ticket Cancellation Refund Platform

## Option 1: EventBridge → Lambda → DynamoDB Streams → Lambda → SQS → Lambda
**Summary:** Event-driven serverless pipeline with DynamoDB as system of record and async settlement notification.

**Services Flow:**
EventBridge → Lambda (Validator) → DynamoDB → DynamoDB Streams → Lambda (Refund Engine) → SQS → Lambda (Settlement Notifier) → S3

### Service Boundary Analysis

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------------|----------|--------------|----------------|
| EventBridge→Lambda(Validator) | Push | Async | Full cancellation event JSON | EventBridgeInvokeLambda | DLQ after 2 retries | event_id in event detail |
| Lambda(Validator)→DynamoDB | Push | Sync | Item with pnr, ticket_number, fare_class, status=PENDING | LambdaWriteDynamoDB | Lambda catches, logs to CloudWatch | event_id as partition key |
| DynamoDB→Streams→Lambda(Engine) | Push | Async | NEW_IMAGE with all attributes | StreamsInvokeLambda | Retry with exponential backoff | event_id in Keys |
| Lambda(Engine)→DynamoDB | Push | Sync | Update: decision, refund_amount, timestamp | LambdaUpdateDynamoDB | Transaction rollback, mark FAILED | event_id for GetItem |
| Lambda(Engine)→SQS | Push | Async | Decision message: event_id, decision, refund | LambdaSendSQS | Retry 3x, then continue | event_id in MessageAttributes |
| SQS→Lambda(Notifier)→S3 | Pull | Async | Batch of decisions, CSV format | SQSInvokeLambda, LambdaWriteS3 | Visibility timeout, then reprocess | event_id per CSV row |

**Risks:**
1. DynamoDB hot partition if single airline dominates traffic during disruption; use ticket_number prefix sharding.
2. Lambda(Engine) timeout on complex fare rules; split into Step Functions for multi-stage approvals.

**Cost Drivers:** DynamoDB on-demand ($1.25/M writes, $0.25/M reads), Lambda invocations ($0.20/M), EventBridge ($1/M events). ~$180/month at 60K events.

---

## Option 2: API Gateway → Step Functions → Lambda (parallel) → DynamoDB → SNS → Lambda
**Summary:** Orchestrated workflow with parallel validation and decision logic, SNS fanout for settlement and audit.

**Services Flow:**
API Gateway → Step Functions → [Lambda(Validator) + Lambda(Fare Rules)] → DynamoDB → SNS → [Lambda(Settlement) + Lambda(Audit)]

### Service Boundary Analysis

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------------|----------|--------------|----------------|
| API Gateway→Step Functions | Push | Sync (wait) | Cancellation event with ticket_number | APIGWStartExecution | 500 error, client retries | execution_id returned to caller |
| Step Functions→Lambda(Validator) | Push | Sync | Event + execution context | StepFunctionsInvokeLambda | Catch state, mark MANUAL_REVIEW | execution_id in context |
| Step Functions→Lambda(FareRules) | Push | Sync (parallel) | fare_class, utilisation_date, cancel_date | StepFunctionsInvokeLambda | Catch state, default REJECT | execution_id in input |
| Lambda(FareRules)→DynamoDB | Push | Sync | Decision record with refund calculation | LambdaPutDynamoDB | Step Functions retry, then fail | ticket_number as sort key |
| DynamoDB→SNS | Push | Async | Decision event with pnr, decision | LambdaPublishSNS | Lambda retry, log failure | event_id in MessageAttributes |
| SNS→Lambda(Settlement/Audit) | Push | Async (fanout) | Filtered by decision type | SNSInvokeLambda | DLQ per subscription | event_id in Message body |

**Risks:**
1. Step Functions 25K execution history limit; archive to S3 after 90 days or lose audit trail.
2. API Gateway 29-second timeout; long fare rule lookups cause client failures.

**Cost Drivers:** Step Functions ($25/M transitions), API Gateway ($3.50/M), Lambda, DynamoDB. ~$240/month with 4 transitions/execution.

---

## Option 3: SQS FIFO → Lambda → Aurora Serverless → EventBridge Pipes → S3 + Athena
**Summary:** Queue-based ordering guarantee with relational DB for complex fare queries and SQL-based settlement reporting.

**Services Flow:**
SQS FIFO → Lambda (Processor) → Aurora Serverless (PostgreSQL) → EventBridge Pipes → S3 → Athena

### Service Boundary Analysis

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------------|----------|--------------|----------------|
| Producer→SQS FIFO | Push | Async | Cancellation event JSON | ProducerSendSQS | Client retry with idempotency token | ticket_number as MessageGroupId |
| SQS→Lambda(Processor) | Pull | Async | Batch up to 10 messages | SQSInvokeLambda | Visibility timeout 6x, then DLQ | event_id in message body |
| Lambda→Aurora | Push | Sync | INSERT with fare logic, UPDATE | LambdaRDSDataAPI | Transaction rollback, partial batch failure | event_id as primary key |
| Aurora→EventBridge Pipes | Pull (CDC) | Async | Row changes from decisions table | PipesReadAurora | Pipe DLQ, retry with backoff | event_id in record identifier |
| Pipes→S3 | Push | Async | Parquet files partitioned by date | PipesWriteS3 | Pipe retry, log to CloudWatch | event_id in Parquet schema |
| Athena→S3 | Pull | Sync | SQL queries for settlement reports | AthenaReadS3 | Query timeout, user reruns | event_id in WHERE clause |

**Risks:**
1. SQS FIFO 300 TPS per MessageGroupId; ticket-level ordering creates bottleneck during disruptions.
2. Aurora Serverless v2 cold start (30s) on first daily cancellation; pre-warm or accept latency.

**Cost Drivers:** Aurora Serverless v2 ACUs ($0.12/ACU-hour, min 0.5 ACU = $43/month), SQS FIFO ($0.50/M after free tier), EventBridge Pipes ($0.40/M). ~$280/month.

---

## Comparison Table

| Criterion | Option 1: EventBridge+DDB | Option 2: Step Functions | Option 3: SQS FIFO+Aurora |
|-----------|---------------------------|--------------------------|---------------------------|
| **Ordering** | Best-effort per pnr | Execution-level only | Strict per ticket_number |
| **Complexity** | Low (5 Lambdas) | Medium (orchestration) | Medium (CDC, SQL) |
| **Settlement Latency** | 2-5 seconds | 1-3 seconds | 5-10 seconds (Pipes lag) |
| **Query Flexibility** | DynamoDB scans limited | DynamoDB scans limited | Full SQL via Athena |
| **Cost (60K/month)** | $180 | $240 | $280 |
| **Operational Overhead** | Minimal | State machine versioning | Aurora capacity tuning |
| **Audit Trail** | S3 CSV files | Execution history + S3 | Native DB + Parquet |
| **Peak Handling** | Auto-scales instantly | 1K concurrent executions | FIFO throttling risk |

**Recommendation:** Option 1 for cost and simplicity; Option 3 if settlement team requires complex SQL joins across od_pairs and fare_classes.

---

## Reviewer cost check (added after generation, not model output)

The model's monthly figures ($180 / $240 / $280) are far too high for 2,000 cancellations/day (~60K/month).
Recalculated from public us-east-1 list prices, before free tier. Assumes 3 Lambda runs per cancellation
at 256 MB / 200 ms and ~1.5 KB of logs per cancellation. Re-check prices on the AWS pricing pages.

| Cost item (60K cancellations/month) | Option 1 | Option 2 | Option 3 |
|---|---|---|---|
| Lambda: 180K runs plus compute | ~$0.20 | ~$0.20 | ~$0.15 |
| Event entry: EventBridge / API Gateway / SQS FIFO | $0.06 | $0.21 | $0.03 |
| DynamoDB writes and stream | ~$0.10 | ~$0.10 | - |
| Step Functions Standard (240K transitions) | - | $6.00 | - |
| Aurora Serverless v2 (0.5 ACU always on) | - | - | ~$44 |
| SNS, SQS, Pipes, Athena, S3 | <$0.10 | <$0.10 | ~$1 |
| CloudWatch Logs (~90 MB) | ~$0.05 | ~$0.05 | ~$0.05 |
| **Estimated total** | **under $1** | **about $7** | **about $45-50** |

**Why:**
- **Option 1** is pay-per-use end to end; doubling volume roughly doubles a bill that is still under $1.
- **Option 2** is dominated by Step Functions Standard (~$25 per million state transitions); Express
  workflows would bring it under $1. The model does not say which workflow type it means.
- **Option 3** is the only one with a fixed floor: Aurora Serverless v2 bills at least 0.5 ACU every hour
  whether or not anyone cancels; RDS Proxy, if used, adds more. Worth it only if settlement needs SQL.

The model's ranking (1 cheapest, 3 dearest) holds; its numbers do not. This strengthens the case for Option 1.
