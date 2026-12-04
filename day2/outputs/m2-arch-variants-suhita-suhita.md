# Architecture options (3) - suhita

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 534/1700_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day on average, with bursts of up to 50/minute for about 30 minutes after a flight disruption; no event may be lost during a burst.
Ordering: Yes - order matters per PNR (a re-booking or second cancellation for the same PNR must not be decided before the earlier event); no ordering is needed across different PNRs.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- No Step Functions today - keep each option to queues, Lambda and a data store.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Option 1: SQS FIFO per PNR → Lambda → DynamoDB Streams → Lambda → S3

**Summary:** Partition cancellations into per-PNR FIFO queues, process with Lambda, store decisions in DynamoDB, stream to settlement S3 bucket.

**Services in order:**
1. API Gateway (REST)
2. Lambda (Router)
3. SQS FIFO queues (one per PNR)
4. Lambda (Refund Decision Engine)
5. DynamoDB table (Decisions)
6. DynamoDB Streams
7. Lambda (Settlement Writer)
8. S3 (Settlement Reports)

---

## Hop 1: API Gateway → Lambda (Router)

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (API Gateway invokes Lambda synchronously) |
| **Sync or Async** | Sync |
| **Payload shape** | JSON: `{event_id, pnr, ticket_number, fare_class, departure_status, no_show_flag, fare_amount}` |
| **IAM role** | API Gateway execution role with `lambda:InvokeFunction` on Router Lambda |
| **Failure path** | API Gateway returns 5xx to caller; caller retries with exponential backoff |
| **correlation_id** | `event_id` in request body, Lambda adds `x-amzn-RequestId` to logs |

## Hop 2: Lambda (Router) → SQS FIFO

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Lambda calls `sqs:SendMessage`) |
| **Sync or Async** | Sync (Lambda waits for SQS ack) |
| **Payload shape** | Same JSON event; MessageGroupId = PNR, MessageDeduplicationId = event_id |
| **IAM role** | Router Lambda execution role with `sqs:SendMessage` on queue pattern `refund-queue-*.fifo` |
| **Failure path** | Lambda retries SendMessage up to 2x; if all fail, writes to DLQ and returns 500 to API Gateway |
| **correlation_id** | `event_id` in message body; SQS MessageId in Lambda logs |

## Hop 3: SQS FIFO → Lambda (Decision Engine)

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Pull (Lambda polls SQS with event source mapping) |
| **Sync or Async** | Async (Lambda processes batch, deletes on success) |
| **Payload shape** | Array of Records, each containing the cancellation JSON |
| **IAM role** | Decision Engine Lambda execution role with `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` |
| **Failure path** | Lambda throws exception → message returns to queue after visibility timeout → retries up to maxReceiveCount (5) → moves to DLQ |
| **correlation_id** | `event_id` from message body; Lambda request ID in CloudWatch |

## Hop 4: Lambda (Decision Engine) → DynamoDB

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Lambda calls `dynamodb:PutItem`) |
| **Sync or Async** | Sync (Lambda waits for write confirmation) |
| **Payload shape** | Item: `{event_id (PK), pnr (GSI), ticket_number, decision, fare_class, refund_amount, timestamp}` |
| **IAM role** | Decision Engine Lambda execution role with `dynamodb:PutItem` on Decisions table |
| **Failure path** | DynamoDB throttle or error → Lambda throws exception → SQS message reprocessed (idempotent PutItem with event_id key) |
| **correlation_id** | `event_id` as partition key; Lambda request ID in CloudWatch and DynamoDB item attribute |

## Hop 5: DynamoDB → DynamoDB Streams → Lambda (Settlement Writer)

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Pull (Lambda polls DynamoDB Stream with event source mapping) |
| **Sync or Async** | Async (stream delivers INSERT/MODIFY records in batches) |
| **Payload shape** | Stream record: `{eventName: INSERT, dynamodb: {NewImage: {event_id, pnr, decision, ...}}}` |
| **IAM role** | Settlement Writer Lambda execution role with `dynamodb:GetRecords`, `dynamodb:GetShardIterator`, `dynamodb:DescribeStream`, `dynamodb:ListStreams` |
| **Failure path** | Lambda error → stream retries batch until success or 24h expiry → bisect batch on repeated failure → unprocessed records logged |
| **correlation_id** | `event_id` from NewImage; stream sequence number in Lambda event |

## Hop 6: Lambda (Settlement Writer) → S3

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Lambda calls `s3:PutObject`) |
| **Sync or Async** | Sync (Lambda waits for S3 confirmation) |
| **Payload shape** | JSONL file: one decision record per line, partitioned by date: `s3://settlement-bucket/year=2025/month=01/day=15/decisions-{timestamp}.jsonl` |
| **IAM role** | Settlement Writer Lambda execution role with `s3:PutObject` on `settlement-bucket/*` |
| **Failure path** | S3 error → Lambda throws exception → DynamoDB Stream retries; duplicate writes are acceptable (append-only) |
| **correlation_id** | `event_id` in each JSONL line; S3 object key includes Lambda invocation timestamp |

---

**Risks:**
1. **Queue proliferation:** With thousands of unique PNRs daily, SQS FIFO queue-per-PNR creates operational overhead (CloudFormation limits, monitoring complexity).
2. **DynamoDB Stream lag:** During burst (50/min × 30min = 1,500 events), stream processing may lag 10-30 seconds, delaying settlement visibility.

**Cost driver:** DynamoDB on-demand writes (2,000/day = $0.30/day) + Lambda invocations (6,000/day = $0.12/day) ≈ $13/month baseline.

---

# Option 2: SQS Standard → Lambda with DynamoDB Locking → EventBridge → Lambda → S3

**Summary:** Single SQS Standard queue, Lambda enforces per-PNR ordering via DynamoDB conditional writes, publishes decisions to EventBridge for settlement.

**Services in order:**
1. API Gateway (REST)
2. Lambda (Ingestion)
3. SQS Standard queue
4. Lambda (Decision Engine with Lock)
5. DynamoDB table (Decisions + Lock)
6. EventBridge (custom bus)
7. Lambda (Settlement Writer)
