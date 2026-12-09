# Architecture options (3) - darshan

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 559/3500_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: Volume: about 2,000 cancellations/day on average; peaks of 50/minute for up to 1 hour after a flight disruption; each event under 2 KB.
Ordering: Ordering: yes per PNR - events for the same pnr must be processed in arrival order and each event_id exactly once (no double refunds); no ordering needed across different PNRs.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- Not in scope: actually paying the refund (payment/BSP settlement); this system only records the decision.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Option 1: SQS FIFO + Lambda + DynamoDB Streams + EventBridge

**Summary:** SQS FIFO queues per PNR guarantee ordering; Lambda processes refund logic; DynamoDB Streams fans decisions to settlement via EventBridge.

**Services in order:**
1. API Gateway (REST)
2. Lambda (Router)
3. SQS FIFO queue (per PNR hash)
4. Lambda (Refund Processor)
5. DynamoDB (Decisions table)
6. DynamoDB Streams
7. EventBridge Pipes
8. EventBridge Event Bus
9. Lambda (Settlement Notifier)
10. S3 (Settlement audit log)

## Service Boundary Analysis

### Hop 1: API Gateway → Lambda Router

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON event body | `apigw-lambda-exec-role` | 5xx to caller | `event_id` in header |

### Hop 2: Lambda Router → SQS FIFO

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Full event + MessageGroupId=PNR | `lambda-sqs-send-role` | DLQ after retries | `event_id` as MessageDeduplicationId |

### Hop 3: SQS FIFO → Lambda Processor

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Pull | Async | Batch up to 10 | `lambda-sqs-poll-role` | Visibility timeout, then DLQ | `event_id` in body |

### Hop 4: Lambda Processor → DynamoDB

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | PutItem: PK=event_id, decision, amounts | `lambda-ddb-write-role` | Lambda retry, SQS redelivery | `event_id` as PK |

### Hop 5: DynamoDB → DynamoDB Streams

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | NEW_IMAGE with decision record | Built-in stream | Stream retention 24h | `event_id` in Keys |

### Hop 6: DynamoDB Streams → EventBridge Pipes

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Pull | Async | Batch stream records | `pipes-ddb-stream-role` | Pipe DLQ after retries | `event_id` extracted to detail |

### Hop 7: EventBridge Pipes → EventBridge Bus

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Custom event: decision, pnr, ticket | `pipes-eventbus-put-role` | Pipe retry policy | `event_id` in detail |

### Hop 8: EventBridge Bus → Lambda Settlement

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Event detail JSON | `eventbus-lambda-invoke-role` | Rule DLQ, Lambda retries | `event_id` in detail |

### Hop 9: Lambda Settlement → S3

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON Lines append | `lambda-s3-write-role` | Lambda retry logic | `event_id` in filename prefix |

## Risks
1. **SQS FIFO throughput ceiling:** 3,000 msg/sec per queue; need PNR hashing across multiple queues for future scale.
2. **DynamoDB Streams to Pipes latency:** typically <1s but can spike to 5s during AWS service events.

**Cost driver:** DynamoDB on-demand writes (~$1.25/million); SQS FIFO requests (~$0.50/million).

---

# Option 2: Step Functions Express + DynamoDB + SNS FIFO

**Summary:** API Gateway invokes Step Functions Express workflow synchronously; DynamoDB stores decisions; SNS FIFO topic notifies settlement subscribers.

**Services in order:**
1. API Gateway (REST)
2. Step Functions (Express workflow)
3. DynamoDB (Idempotency check)
4. Lambda (Refund Decision)
5. DynamoDB (Decisions table)
6. SNS FIFO topic
7. SQS FIFO queue (Settlement subscriber)
8. Lambda (Settlement Writer)
9. S3 (Audit log)

## Service Boundary Analysis

### Hop 1: API Gateway → Step Functions

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON event, 5min timeout | `apigw-sfn-exec-role` | 5xx to caller | `event_id` as execution name |

### Hop 2: Step Functions → DynamoDB (Idempotency)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | ConditionExpression: attribute_not_exists | `sfn-ddb-access-role` | ConditionalCheckFailed = duplicate | `event_id` as PK |

### Hop 3: Step Functions → Lambda Decision

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | Event payload JSON | `sfn-lambda-invoke-role` | Step retry, then fail | `event_id` in input |

### Hop 4: Lambda Decision → DynamoDB

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | PutItem with decision, timestamp | `lambda-ddb-write-role` | Lambda exception, Step catches | `event_id` as PK |

### Hop 5: Step Functions → SNS FIFO

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | MessageGroupId=PNR, decision payload | `sfn-sns-publish-role` | Step retry, then fail | `event_id` as MessageDeduplicationId |

### Hop 6: SNS FIFO → SQS FIFO

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | SNS wrapper + message body | SNS subscription policy | Subscription DLQ | `event_id` in MessageAttributes |

### Hop 7: SQS FIFO → Lambda Settlement

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Pull | Async | Batch up to 10 | `lambda-sqs-poll-role` | Visibility timeout, DLQ | `event_id` unwrapped from SNS |

### Hop 8: Lambda Settlement → S3

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON Lines append | `lambda-s3-write-role` | Lambda retry, SQS redelivery | `event_id` in object key |

## Risks
1. **Step Functions Express 5-minute timeout:** if Lambda decision logic grows complex, may hit execution limit.
2. **SNS FIFO ordering scope:** MessageGroupId per PNR requires careful fan-out; subscriber must handle ordering.

**Cost driver:** Step Functions Express ($1/million requests); SNS FIFO ($0.50/million + data transfer).

---

# Option 3: EventBridge Scheduler + Lambda + Aurora Serverless + S3 Event Notifications

**Summary:** EventBridge Scheduler queues cancellations with PNR-based rate; Lambda processes with Aurora for ACID; S3 event notifications trigger settlement.

**Services in order:**
1. API Gateway (REST)
2. Lambda (Ingestion)
3. EventBridge Scheduler (one-time schedule per event)
4. Lambda (Refund Processor)
5. Aurora Serverless v2 PostgreSQL
6. S3 (Decision files, partitioned by hour)
7. S3 Event Notifications
8. Lambda (Settlement Indexer)
9. DynamoDB (Settlement index)

## Service Boundary Analysis

### Hop 1: API Gateway → Lambda Ingestion

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON event body | `apigw-lambda-exec-role` | 5xx to caller | `event_id` in header |

### Hop 2: Lambda Ingestion → EventBridge Scheduler

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | CreateSchedule: at=now+PNR_offset, target=Lambda | `lambda-scheduler-create-role` | Lambda retry logic | `event_id` as schedule name |

### Hop 3: EventBridge Scheduler → Lambda Processor

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Event payload JSON | `scheduler-lambda-invoke-role` | Scheduler retry, DLQ | `event_id` in input |

### Hop 4: Lambda Processor → Aurora Serverless

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | SQL INSERT with transaction | `lambda-rds-data-api-role` | Lambda retry, scheduler redelivery | `event_id` as unique constraint |

### Hop 5: Lambda Processor → S3

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | PutObject: decision JSON | `lambda-s3-write-role` | Lambda retry logic | `event_id` in object key |

### Hop 6: S3 → S3 Event Notifications

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | s3:ObjectCreated event | Bucket notification config | No retry, lost event | `event_id` in object key |

### Hop 7: S3 Event → Lambda Settlement

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | S3 event JSON | `s3-lambda-invoke-role` | Lambda retry, no DLQ | `event_id` parsed from key |

### Hop 8: Lambda Settlement → DynamoDB

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | PutItem: settlement index record | `lambda-ddb-write-role` | Lambda retry logic | `event_id` as PK |

## Risks
1. **EventBridge Scheduler scale limits:** 1 million schedules per region; must delete after execution to avoid quota.
2. **S3 Event Notifications no DLQ:** if Lambda Settlement fails, event lost; need CloudWatch Logs parsing for recovery.

**Cost driver:** Aurora Serverless v2 ACU-hours (~$0.12/ACU-hour, min 0.5 ACU); EventBridge Scheduler ($1/million invocations).

---

# Comparison Table

| Criterion | Option 1: SQS FIFO | Option 2: Step Functions | Option 3: Scheduler + Aurora |
|-----------|-------------------|------------------------|----------------------------|
| **PNR ordering** | FIFO queue per PNR hash | SNS FIFO MessageGroupId | Scheduler time offset per PNR |
| **Exactly-once** | SQS deduplication + DDB PK | DDB conditional write | Aurora unique constraint |
| **Settlement latency** | <2s (Streams + Pipes) | <1s (SNS immediate) | 5-30s (S3 event delay) |
| **Operational complexity** | Medium (queue management) | Low (managed workflow) | High (scheduler cleanup, Aurora) |
| **Cost at 2K/day** | ~$15/month | ~$20/month | ~$50/month (Aurora minimum) |
| **Peak burst (50/min)** |

_[answer cut off at the token limit: score what is here and note it as a finding]_
