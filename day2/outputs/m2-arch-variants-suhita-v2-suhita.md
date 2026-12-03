# Architecture options (3) - suhita

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 763/1700_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day on average, with bursts of up to 50/minute for about 30 minutes after a flight disruption; no event may be lost during a burst.
Ordering: Yes - order matters per PNR (a re-booking or second cancellation for the same PNR must not be decided before the earlier event); no ordering is needed across different PNRs.
Entry point: the producer already publishes each event to SQS; no public API is needed.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## MUST (from the review of the previous answer)
- Where ordering is needed, use ONE SQS FIFO queue with MessageGroupId = pnr and MessageDeduplicationId = event_id - never a queue per PNR.
- Lambda SQS event source mapping with ReportBatchItemFailures; on FIFO, stop at the first failure and return it and every later messageId. Say what a DLQ move does to per-PNR order.
- Settlement output is exactly-once per event_id (write by key, never append duplicates).
- correlation_id travels in SQS messageAttributes (minted only if absent) and is logged on every line.
- Every IAM statement scoped to a named resource ARN; no wildcards.

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- No Step Functions today - keep each option to queues, Lambda and a data store.
- No API Gateway.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.
Max 600 words in total. Use tables only - no example payloads, no prose paragraphs.


## Bedrock answer

# Option 1: SQS FIFO → Lambda → DynamoDB (single-table) → EventBridge → Lambda → S3

**Summary:** FIFO queue enforces per-PNR order; decision Lambda writes to DynamoDB; EventBridge rule triggers settlement Lambda writing to S3.

## Services Flow
SQS FIFO → Lambda (Decision) → DynamoDB → EventBridge → Lambda (Settlement) → S3

## Hop 1: SQS FIFO → Lambda (Decision)

| Aspect | Answer |
|--------|--------|
| Push or Pull | Pull (Lambda event source mapping, batch size 10, max concurrency 2 per MessageGroupId) |
| Sync or Async | Async |
| Payload | SQS message body = event JSON; messageAttributes = {correlation_id: string, pnr: string} |
| IAM Role | Lambda execution role with `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on `arn:aws:sqs:us-east-1:ACCOUNT:cancellation-fifo.fifo` |
| Failure Path | ReportBatchItemFailures returns first failed messageId + all subsequent; after maxReceiveCount=3 → DLQ `cancellation-dlq.fifo`; **DLQ move breaks per-PNR order** |
| correlation_id | Read from messageAttributes; mint UUID if absent; log on every line |

## Hop 2: Lambda (Decision) → DynamoDB

| Aspect | Answer |
|--------|--------|
| Push or Pull | Push (Lambda PutItem) |
| Sync or Async | Sync |
| Payload | PK=event_id, SK=pnr, decision, refund_amount, timestamp, correlation_id, fare_class, departure_status |
| IAM Role | Lambda execution role with `dynamodb:PutItem` on `arn:aws:dynamodb:us-east-1:ACCOUNT:table/RefundDecisions` |
| Failure Path | Lambda retries 2x with exponential backoff; if all fail, message returns to FIFO queue; blocks MessageGroupId |
| correlation_id | Written as attribute; indexed via GSI for tracing |

## Hop 3: DynamoDB → EventBridge

| Aspect | Answer |
|--------|--------|
| Push or Pull | Push (DynamoDB Streams → EventBridge Pipes) |
| Sync or Async | Async |
| Payload | EventBridge event: detail-type=RefundDecision, detail={event_id, pnr, decision, refund_amount, correlation_id} |
| IAM Role | Pipes execution role with `dynamodb:DescribeStream`, `dynamodb:GetRecords`, `dynamodb:GetShardIterator` on stream ARN; `events:PutEvents` on `arn:aws:events:us-east-1:ACCOUNT:event-bus/default` |
| Failure Path | Pipes retries 3x; failed events → DLQ SQS `settlement-pipe-dlq`; settlement team loses visibility until manual replay |
| correlation_id | Passed in event detail |

## Hop 4: EventBridge → Lambda (Settlement)

| Aspect | Answer |
|--------|--------|
| Push or Pull | Push (EventBridge rule invokes Lambda) |
| Sync or Async | Async |
| Payload | Event detail from EventBridge |
| IAM Role | EventBridge with `lambda:InvokeFunction` on `arn:aws:lambda:us-east-1:ACCOUNT:function:settlement-writer`; Lambda execution role implicit |
| Failure Path | Lambda retries 2x; if fail → EventBridge DLQ `settlement-lambda-dlq`; settlement record missing |
| correlation_id | Extracted from event.detail; logged |

## Hop 5: Lambda (Settlement) → S3

| Aspect | Answer |
|--------|--------|
| Push or Pull | Push (Lambda PutObject with key=event_id) |
| Sync or Async | Sync |
| Payload | JSON object per event_id: {event_id, pnr, decision, refund_amount, timestamp, correlation_id} |
| IAM Role | Lambda execution role with `s3:PutObject` on `arn:aws:s3:::settlement-records/decisions/*` |
| Failure Path | Lambda retries 2x; if fail, event lost from S3 but remains in DynamoDB; settlement query incomplete |
| correlation_id | Written in object metadata and body |

## Risks
1. **DLQ breaks ordering**: Moving a failed message to DLQ allows later PNR events to proceed, violating per-PNR order guarantee.
2. **Dual-write inconsistency**: DynamoDB write succeeds but EventBridge Pipes fails → decision exists but settlement team never sees it.

## Cost Driver
DynamoDB WCU (2,000/day = negligible); Lambda invocations (4,000/day); S3 PUT requests.

---

# Option 2: SQS FIFO → Lambda → DynamoDB (with TTL for idempotency) → DynamoDB Streams → Lambda → S3

**Summary:** Single Lambda reads FIFO, writes decision to DynamoDB; DynamoDB Streams triggers settlement Lambda; exactly-once via conditional writes.

## Services Flow
SQS FIFO → Lambda (Decision+Settlement) → DynamoDB → DynamoDB Streams → Lambda (Settlement) → S3

## Hop 1: SQS FIFO → Lambda (Decision)

| Aspect | Answer |
|--------|--------|
| Push or Pull | Pull (event source mapping, batch size 10, max concurrency 2 per MessageGroupId) |
| Sync or Async | Async |
| Payload | Message body = event JSON; messageAttributes = {correlation_id, pnr} |
| IAM Role | Lambda execution role with `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on `arn:aws:sqs:us-east-1:ACCOUNT:cancellation-fifo.fifo` |
| Failure Path | ReportBatchItemFailures; maxReceiveCount=3 → `cancellation-dlq.fifo`; **breaks per-PNR order** |
| correlation_id | Read from messageAttributes; mint if absent |

## Hop 2: Lambda (Decision) → DynamoDB

| Aspect | Answer |
|--------|--------|
| Push or Pull | Push (PutItem with condition: attribute_not_exists(event_id)) |
| Sync or Async | Sync |
| Payload | PK=event_id, decision, refund_amount, pnr, correlation_id, timestamp, ttl (30 days) |
| IAM Role | Lambda execution role with `dynamodb:PutItem` on `arn:aws:dynamodb:us-east-1:ACCOUNT:table/RefundDecisions` |
| Failure Path | Con
