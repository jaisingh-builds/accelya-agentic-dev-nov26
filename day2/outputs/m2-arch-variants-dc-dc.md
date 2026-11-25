# Architecture options (3) - dc

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 540/2141_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day, peaks of 50/minute after a flight disruption.
Ordering: Order matters per pnr only: events for the same pnr (e.g. re-issue then cancel) must be decided in arrival order; no ordering is needed across different PNRs.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- No refund payout: this flow decides and records the refund only; paying it is the settlement system's job.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.


## Bedrock answer

# Architecture Option 1: EventBridge + Lambda + DynamoDB Streams

**Summary:** Event-driven pipeline using EventBridge for ingestion, Lambda for decision logic, DynamoDB for state, and streams for settlement visibility.

**Services in order:**
EventBridge → Lambda (Decision Engine) → DynamoDB → DynamoDB Streams → Lambda (Settlement Notifier) → SQS (Settlement Queue)

## Hop Analysis

| Hop | Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------|----------|--------------|----------------|
| EventBridge → Lambda | Push | Async | Full cancellation event JSON | EventBridgeInvokeLambda | DLQ after 2 retries | event_id in event detail |
| Lambda → DynamoDB | Push | Sync | Decision record with pnr key | LambdaPutDynamoDB | Lambda catches, logs, fails invocation | event_id as sort key |
| DynamoDB → Streams | Push | Async | NEW_IMAGE with decision attributes | N/A (native) | Stream retries 24hrs | event_id in record |
| Streams → Lambda | Push | Async | Stream record batch (max 100) | StreamsInvokeLambda | Bisect batch on failure | event_id extracted from record |
| Lambda → SQS | Push | Sync | Settlement message with decision | LambdaSendSQS | Lambda retries 3x exponential backoff | event_id in MessageAttributes |

**PNR Ordering Strategy:** DynamoDB item with pnr as partition key, event_id as sort key; Lambda uses conditional writes checking last_processed_event_id attribute to enforce order.

## Risks
1. **Ordering violation risk:** Concurrent Lambda invocations for same pnr may race; conditional write failures trigger retries that could exhaust attempts during peak disruptions.
2. **DynamoDB hot partition risk:** Major flight cancellation (e.g., weather) creates 50 events/min for same od_pair, potentially throttling writes if pnr distribution is skewed.

**Cost driver:** Lambda invocations (6M/month) + DynamoDB WCU for 60K writes/month.

---

# Architecture Option 2: SQS FIFO + Step Functions + Aurora Serverless

**Summary:** Queue-based with FIFO guarantees per pnr, Step Functions orchestrating decision workflow, Aurora for durable settlement records.

**Services in order:**
API Gateway → SQS FIFO → Lambda (Poller) → Step Functions → Lambda (Decision) → Aurora Serverless v2 → EventBridge → Lambda (Settlement Publisher)

## Hop Analysis

| Hop | Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------|----------|--------------|----------------|
| API Gateway → SQS FIFO | Push | Sync | Cancellation event with pnr MessageGroupId | APIGatewaySendSQS | 500 error to caller | event_id in MessageDeduplicationId |
| SQS → Lambda | Pull | Async | Batch up to 10 messages | SQSInvokeLambda | Visibility timeout, 3 receives → DLQ | event_id in message body |
| Lambda → Step Functions | Push | Sync | Event payload as execution input | LambdaStartExecution | Lambda catches, returns to queue | event_id as execution name |
| Step Functions → Lambda | Push | Sync | Task input with cancellation data | StepFunctionsInvokeLambda | Retry 3x exponential, Catch state | event_id in input |
| Lambda → Aurora | Push | Sync | INSERT with pnr, decision, fare_class | LambdaRDSDataAPI | Transaction rollback, Lambda fails, SF retries | event_id as primary key |
| Aurora → EventBridge | Push | Async | Custom event via Lambda after commit | LambdaPutEvents | Lambda logs failure, continues | event_id in detail |

**PNR Ordering Strategy:** SQS FIFO MessageGroupId = pnr ensures per-pnr ordering; single consumer Lambda processes one pnr group at a time.

## Risks
1. **FIFO throughput ceiling:** SQS FIFO limited to 300 TPS per MessageGroupId; if single pnr gets 50 cancels/min during IROPS, approaches limit and adds latency.
2. **Aurora cold start:** Serverless v2 scales from 0.5 ACU; first query after idle period takes 15-30s, blocking Step Functions execution and timing out Lambda.

**Cost driver:** Step Functions state transitions (120K/month) + Aurora ACU-hours for intermittent load.

---

# Architecture Option 3: S3 + Lambda + Athena + SNS Fanout

**Summary:** Event landing in S3, Lambda processes with idempotency, Athena for settlement queries, SNS for multi-subscriber notifications.

**Services in order:**
EventBridge → Lambda (Ingestion) → S3 (Events Bucket) → Lambda (Decision Processor) → DynamoDB + S3 (Decisions Bucket) → SNS Topic → SQS (Settlement) + Lambda (Audit Logger)

## Hop Analysis

| Hop | Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----|-----------|------------|---------|----------|--------------|----------------|
| EventBridge → Lambda | Push | Async | Cancellation event from source | EventBridgeInvokeLambda | DLQ after retries exhausted | event_id in detail |
| Lambda → S3 | Push | Sync | JSON object keyed by pnr/date/event_id | LambdaPutS3 | Lambda retries with exponential backoff | event_id in object key |
| S3 → Lambda | Push | Async | S3 event notification per object | S3InvokeLambda | Retry async 3x, SQS DLQ | event_id parsed from key |
| Lambda → DynamoDB+S3 | Push | Sync | Decision to DDB, full record to S3 | LambdaWriteBoth | TransactWriteItems ensures atomicity or full rollback | event_id in both stores |
| Lambda → SNS | Push | Sync | Decision summary without fare_amount | LambdaPublishSNS | Lambda catches, writes to DLQ table | event_id in MessageAttributes |
| SNS → SQS+Lambda | Push | Async | Fanout to multiple subscribers | SNStoSQS, SNSInvokeLambda | Each subscriber has independent retry/DLQ | event_id forwarded from SNS |

**PNR Ordering Strategy:** Lambda reads S3 prefix (s3://bucket/pnr=LM4K8D/) to list events, sorts by event_id timestamp suffix, processes sequentially with DynamoDB lock (pnr as key, ttl 60s).

## Risks
1. **S3 eventual consistency risk:** Though rare post-2020, LIST after PUT may miss newest object; Lambda might process events out-of-order if lock expires during long-running decision.
2. **Distributed lock contention:** High cancellation rate for popular od_pair (e.g., LHR-JFK) means many pnrs; if lock implementation uses polling, Lambda costs spike and DynamoDB throttles.

**Cost driver:** S3 PUT/GET requests (120K/month) + Lambda duration for S3 prefix scans.

---

# Comparison Table

| Criterion | Option 1: EventBridge+Streams | Option 2: SQS FIFO+Step Functions | Option 3: S3+SNS Fanout |
|-----------|-------------------------------|-----------------------------------|-------------------------|
| **Ordering guarantee** | Application-level conditional writes | Native FIFO per MessageGroupId | Application-level distributed lock |
| **Peak throughput** | 1000 TPS (Lambda concurrency) | 300 TPS per pnr (FIFO limit) | 5000 TPS (S3 prefix scaling) |
| **Settlement visibility** | DynamoDB Streams real-time push | EventBridge after Aurora commit | SNS fanout to multiple consumers |
| **Operational complexity** | Low: managed services, no polling | Medium: Step Functions state management | High: custom lock, S3 list operations |
| **Cost at 2K/day** | $45/month | $85/month | $30/month |
| **IROPS resilience** | DLQ captures failures, manual replay | FIFO bottleneck, queue backlog grows | S3 absorbs burst, async processing |
| **Audit trail** | DynamoDB point-in-time recovery | Aurora transaction log + backups | S3 versioning, Athena queryable forever |

---

# Monthly cost at 60,000 cancellations/day (added by Claude Code, not Bedrock)

**Volume:** 60,000 events/day × 30 = **1.8 million events/month** (average ~0.7/s).

**Assumptions:** us-east-1 list prices, **free tier excluded**; Lambda 256 MB, ~200 ms per invocation, one invocation per event per function; ~2 KB per decision record; ~1 KB of logs per Lambda invocation (CloudWatch ingestion $0.50/GB); DynamoDB on-demand; SQS 3 requests per message (send, receive, delete). Verify with the AWS Pricing Calculator before quoting.

**Unit prices used:** Lambda $0.20/M requests + $0.0000166667/GB-s · EventBridge $1.00/M events · DynamoDB $0.625/M write units, $0.125/M read units, $0.25/GB-month · SQS standard $0.40/M, FIFO $0.50/M requests · SNS $0.50/M publishes · API Gateway REST $3.50/M · Step Functions Standard $0.025/1,000 transitions, Express $1.00/M + duration · Aurora Serverless v2 $0.12/ACU-hour, I/O $0.20/M, Data API $0.35/M · S3 PUT/LIST $0.005/1,000, GET $0.0004/1,000, $0.023/GB-month.

### Option 1 — EventBridge + Lambda + DynamoDB Streams

| Item | Calculation | $/month |
|---|---|---|
| EventBridge | 1.8M events | 1.80 |
| Lambda × 2 (decision, notifier) | 2 × (1.8M req + 90K GB-s) | 3.72 |
| DynamoDB writes | decision + order-state, 4 WRU/event → 7.2M | 4.50 |
| DynamoDB reads | 1 read/event → 1.8M | 0.23 |
| DynamoDB storage | ~3.6 GB added per month | 0.90 |
| DynamoDB Streams → Lambda | free when read by a Lambda trigger | 0.00 |
| SQS standard | 5.4M requests | 2.16 |
| CloudWatch Logs | 2 Lambdas × 1.8 GB | 1.80 |
| **Total** | | **≈ $15** |

### Option 2 — API Gateway + SQS FIFO + Step Functions + Aurora Serverless v2

| Item | Calculation | $/month |
|---|---|---|
| API Gateway (REST) | 1.8M requests | 6.30 |
| SQS FIFO | 5.4M requests | 2.70 |
| Lambda × 3 (poller, decision, publisher) | 3 × 1.86 | 5.58 |
| Step Functions **Standard** | ~5 transitions × 1.8M = 9M | **225.00** |
| Aurora Serverless v2 | avg 1 ACU × 730 h (min 0.5 ACU always on) | 87.60 |
| Aurora storage + I/O + Data API | 3.6 GB + 9M I/O + 1.8M calls | 2.79 |
| EventBridge | 1.8M events | 1.80 |
| CloudWatch Logs | 3 Lambdas × 1.8 GB | 2.70 |
| **Total (Standard workflows)** | | **≈ $335** |
| **Total (Express workflows, ~$3.70 instead of $225)** | | **≈ $114** |

### Option 3 — S3 landing + Lambda + DynamoDB + SNS fan-out

| Item | Calculation | $/month |
|---|---|---|
| EventBridge | 1.8M events | 1.80 |
| Lambda × 3 (ingest, decision, audit) | 3 × 1.86 + longer decision run (LIST + GET) | 7.08 |
| S3 PUT (events + decisions) | 3.6M PUTs | 18.00 |
| S3 LIST (per-PNR prefix scan) | 1.8M LISTs | 9.00 |
| S3 GET + storage | 1.8M GETs + ~7 GB | 0.89 |
| DynamoDB (TransactWrite + lock acquire/release) | ~6 WRU/event → 10.8M + storage | 7.65 |
| SNS | 1.8M publishes (delivery to SQS/Lambda free) | 0.90 |
| SQS standard | 5.4M requests | 2.16 |
| CloudWatch Logs | 3 Lambdas × 1.8 GB | 2.70 |
| **Total** | | **≈ $50** |

### Cost comparison

| | Option 1 | Option 2 | Option 3 |
|---|---|---|---|
| **$/month at 60K/day** | **≈ $15** | ≈ $335 (Standard) / ≈ $114 (Express) | ≈ $50 |
| Biggest cost driver | DynamoDB writes | Step Functions transitions + Aurora always-on ACUs | S3 PUT/LIST requests |
| Cost per 1,000 decisions | ≈ $0.008 | ≈ $0.19 / ≈ $0.06 | ≈ $0.03 |
| Scales with volume? | Linear, no fixed cost | Aurora is a fixed floor (~$44/month at 0.5 ACU) | Linear, no fixed cost |

**Notes:**
- Bedrock's estimates above ($45 / $85 / $30 at 2K/day) are not consistent with list prices; at 60K/day Option 1 is the cheapest, not Option 3.
- Option 2 only makes sense with **Express** workflows; Standard workflows cost ~60× more for this pattern.
- Free tier (1M Lambda requests, 400K GB-s, 1M SQS requests, 25 GB DynamoDB storage) would cut each total by roughly $2–8 in a new account.
