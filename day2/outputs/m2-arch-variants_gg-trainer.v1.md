# Architecture options (3) - trainer

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 553/2719_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day, peaks of 50/minute after a flight disruption>
Ordering: as per Ticket

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- refund Fare should be less than orinal fare
- Cancelled ticket should not be Utilised
- If Utilization date and cancel date difference is less than 2 days then refund only 50% of fare and Full taxes
- If Utilization date and cancel date is same then no afre is refunded only taxes will be refunded 


## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Architecture Option 1: EventBridge + Lambda + DynamoDB Streams

**Summary:** Event-driven serverless pipeline using EventBridge rules to route cancellations through Lambda refund logic into DynamoDB with Streams triggering settlement notifications.

**Services in order:**
EventBridge → Lambda (Refund Engine) → DynamoDB → DynamoDB Streams → Lambda (Settlement Publisher) → SNS → SQS (Settlement Queue)

## Service Boundary Analysis

### Hop 1: EventBridge → Lambda (Refund Engine)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | JSON event with pnr, ticket_number, fare_class | EventBridgeInvokeLambdaRole | DLQ after 2 retries | event_id in EventBridge metadata |

### Hop 2: Lambda (Refund Engine) → DynamoDB

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | Item: decision, refund_amount, ticket_number, timestamp | LambdaExecutionRole with dynamodb:PutItem | Lambda retry, then DLQ | event_id as partition key |

### Hop 3: DynamoDB → DynamoDB Streams

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Stream record with NEW_IMAGE | N/A (native integration) | Stream retries, then expires | event_id in record keys |

### Hop 4: DynamoDB Streams → Lambda (Settlement Publisher)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Batch of stream records | LambdaStreamExecutionRole | Bisect batch, then DLQ | event_id extracted from records |

### Hop 5: Lambda (Settlement Publisher) → SNS

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Settlement message: decision, ticket_number, refund | LambdaExecutionRole with sns:Publish | Lambda retry logic | event_id in message attributes |

### Hop 6: SNS → SQS (Settlement Queue)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | SNS wrapper around settlement message | SNS service role | Message retention 14 days | event_id preserved in attributes |

## Risks
1. **DynamoDB hot partition risk** if ticket_number distribution skews heavily toward specific fare_classes or od_pairs during mass cancellations.
2. **Lambda cold starts** during disruption peaks may breach 50/min processing target, causing EventBridge throttling and delayed refund decisions.

**Cost driver:** DynamoDB write capacity units during peaks; Lambda invocations (4M/month).

---

# Architecture Option 2: Step Functions Express + Lambda + S3 + EventBridge

**Summary:** Step Functions orchestrates refund validation workflow with Lambda functions, persists decisions to S3, triggers settlement via EventBridge custom bus.

**Services in order:**
API Gateway → Step Functions (Express) → Lambda (Validate) → Lambda (Calculate Refund) → S3 → EventBridge (Custom Bus) → Lambda (Settlement Handler)

## Service Boundary Analysis

### Hop 1: API Gateway → Step Functions (Express)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | Cancellation event JSON | APIGatewayStepFunctionsRole | 500 error to caller | execution_id generated by Step Functions |

### Hop 2: Step Functions → Lambda (Validate)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | Event with pnr, ticket_number, departure_status | StepFunctionsExecutionRole | Catch state, mark MANUAL_REVIEW | execution_id in task input |

### Hop 3: Step Functions → Lambda (Calculate Refund)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | Validated event plus utilization_date, cancel_date | StepFunctionsExecutionRole | Catch state, fallback calculation | execution_id in context object |

### Hop 4: Lambda (Calculate) → S3

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | JSON decision object partitioned by date | LambdaExecutionRole with s3:PutObject | Lambda retry, Step Functions fails | execution_id as object metadata |

### Hop 5: S3 → EventBridge (Custom Bus)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | S3 event notification with object key | S3 service role | Event lost if bus unavailable | execution_id in object key |

### Hop 6: EventBridge → Lambda (Settlement Handler)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | EventBridge event with S3 details | EventBridgeInvokeLambdaRole | DLQ after retries | execution_id parsed from S3 key |

## Risks
1. **S3 eventual consistency** may delay settlement notifications if EventBridge rule triggers before object fully available across replicas.
2. **Step Functions Express 5-minute timeout** insufficient if external fare validation API (not mentioned but typical) becomes slow during disruptions.

**Cost driver:** Step Functions state transitions (6K/day); S3 PUT requests and storage.

---

# Architecture Option 3: SQS FIFO + Lambda + Aurora Serverless + SNS Fanout

**Summary:** FIFO queue ensures ticket-order processing, Lambda writes decisions to Aurora Serverless, SNS fans out to settlement team and downstream systems.

**Services in order:**
SQS FIFO → Lambda (Refund Processor) → Aurora Serverless (PostgreSQL) → Lambda (Settlement Notifier) → SNS Topic → SQS (Settlement) + SQS (Audit)

## Service Boundary Analysis

### Hop 1: Producer → SQS FIFO

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Cancellation event with MessageGroupId=ticket_number | ProducerRole with sqs:SendMessage | Retry with exponential backoff | MessageId assigned by SQS |

### Hop 2: SQS FIFO → Lambda (Refund Processor)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Pull | Async | Batch of 10 messages | LambdaExecutionRole with sqs:ReceiveMessage | Visibility timeout, then redrive to DLQ | MessageId in event records |

### Hop 3: Lambda → Aurora Serverless

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Sync | INSERT with decision, ticket_number, refund_amount, fare_class | LambdaRDSProxyRole via RDS Proxy | Transaction rollback, Lambda retries message | MessageId stored in decisions table |

### Hop 4: Lambda → Lambda (Settlement Notifier)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Invoke with decision payload | LambdaExecutionRole with lambda:InvokeFunction | Async invoke retry twice | MessageId in invocation payload |

### Hop 5: Lambda (Settlement Notifier) → SNS Topic

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Settlement record: pnr, decision, od_pair | LambdaExecutionRole with sns:Publish | Lambda DLQ after retries | MessageId in SNS attributes |

### Hop 6: SNS → SQS (Settlement + Audit)

| Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------------|----------|--------------|----------------|
| Push | Async | Fanout to multiple subscribers | SNS service role | Individual queue DLQs | MessageId propagated to all queues |

## Risks
1. **Aurora Serverless cold start** (up to 30 seconds) during low-traffic periods causes Lambda timeouts and SQS message reprocessing.
2. **FIFO throughput limit** (300 TPS per group) becomes bottleneck if single ticket_number receives many rapid cancellations during schedule changes.

**Cost driver:** Aurora Serverless ACU-hours; Lambda duration for database connections.

---

# Comparison Table

| Criterion | Option 1: EventBridge+Streams | Option 2: Step Functions+S3 | Option 3: SQS FIFO+Aurora |
|-----------|-------------------------------|----------------------------|---------------------------|
| **Ordering guarantee** | None (EventBridge unordered) | None (parallel executions) | Strong (FIFO per ticket) |
| **Settlement latency** | <2 sec (stream trigger) | 3-8 sec (S3 notification) | <3 sec (direct invoke) |
| **Operational complexity** | Low (managed streams) | Medium (workflow monitoring) | Medium (RDS Proxy, ACU scaling) |
| **Cost at 2K/day** | $45/month | $65/month | $120/month |
| **Peak burst handling** | Excellent (auto-scale) | Good (Express concurrency) | Limited (FIFO throttling) |
| **Audit trail** | DynamoDB point-in-time | S3 immutable objects | Aurora transaction log |
