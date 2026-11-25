# Architecture options (3) - trainer

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 1422/3500_

## Prompt

## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1, AWS SAM,
Python 3.12 Lambda). Use only AWS service integrations that exist today; if a hop needs glue code, show the Lambda.

## CONTEXT
Business flow: a passenger or agent cancels a ticket. Each cancellation event must get exactly ONE refund
decision (APPROVE / REJECT / MANUAL_REVIEW), and the settlement team must see EVERY decision - none may be lost.
- Cancellation event fields: event_id, pnr, ticket_number, airline_code, fare_class, departure_status,
  no_show_flag, cancellation_date (YYYY-MM-DD), correlation_id (SQS message attribute; mint one if absent).
- Original issued ticket (the source of truth for money and coupon state) lives in a ticket store keyed by
  ticket_number: fare_amount, tax_amount, currency, utilisation_date (scheduled travel date of the coupon,
  YYYY-MM-DD), coupon_status (OPEN / USED / REFUNDED). Refunds are computed from the ORIGINAL ticket, never
  from amounts in the cancellation event.
- Volume: 2,000 cancellations/day (~60,000/month), peaks of 50/minute after a flight disruption.
- Ordering: events for the same ticket_number are processed in arrival order. A second cancellation of an
  already decided ticket returns the stored decision - never a second refund.
- Settlement visibility: every decision is stored durably and delivered to settlement (queue, table or
  file - say which), with a failure path that never drops a decision silently.

## RULES (first match wins; refund money is Decimal, ROUND_HALF_UP, 2 dp)
1. R-NOSHOW   no_show_flag true                          -> REJECT, refund 0
2. R-DEPARTED departure_status == "departed"             -> REJECT, refund 0
3. R-USED     coupon_status USED or REFUNDED              -> REJECT, refund 0 (a used ticket is never refunded)
4. R-SAMEDAY  cancellation_date == utilisation_date       -> APPROVE, fare 0, taxes 100 %
5. R-LATE     utilisation_date - cancellation_date < 2 days -> APPROVE, fare 50 %, taxes 100 %
6. Fare family: FLEX (Y, B, M) and BUSINESS (J, C, D) fare 100 %; SAVER (K, L, Q, V) fare 75 %; taxes 100 %
7. R-UNKNOWN  any other fare_class                        -> MANUAL_REVIEW, refund 0
Caps: refund fare never exceeds the original fare_amount; total refund never exceeds fare_amount + tax_amount.
Outcome fields: decision, refund_rule_id, refund_fare_amount, refund_tax_amount, refund_total, currency.

## EXAMPLES
Original ticket fare_amount "4120.00", tax_amount "680.00", fare_class "K", utilisation_date 2026-12-05,
coupon OPEN; cancellation_date 2026-11-24, scheduled, no_show false
-> APPROVE, R-SAVER, refund_fare 3090.00, refund_tax 680.00, refund_total 3770.00
Same ticket cancelled on 2026-12-04 -> APPROVE, R-LATE, refund_fare 2060.00, refund_tax 680.00

## MUST
- Six service-boundary answers (push/pull, sync/async + timeout, payload contract, IAM principal with named
  actions on resource ARNs, failure path with retry counts, correlation_id carried on that hop) for EVERY hop.
- Idempotency under at-least-once delivery: name the key and the conditional write that prevents a double refund.
- A system failure goes to retry / DLQ / MANUAL_REVIEW - never to an automatic REJECT.
- Security: authenticated entry point (if any API), IAM least privilege with aws:SourceArn on service invoke
  permissions, encryption at rest (KMS), S3 Block Public Access, PII (passenger_name, contact_email) dropped at
  the first hop and never stored or forwarded.
- Logs: one JSON object per line with ts, level, service, correlation_id, boundary, message; identifiers and
  counts only.
- Resource names start accelya-m2-<learner>-; at most 10 Lambda functions in total.

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails, fare amounts or refund amounts.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, a six-question
table for every hop, two risks, and a monthly cost estimate at 60,000 cancellations with one line per service
(unit price used, quantity, total) and the assumptions. End with a comparison table that shows which option
meets ordering, idempotency and "settlement sees every decision", and a recommendation. Max 1,400 words.


## Bedrock answer

# Three Architecture Options for Airline Ticket Cancellation Refund Processing

---

## Option 1: SQS → Lambda → DynamoDB → EventBridge → Settlement Lambda

**Summary:** Event-driven pipeline with DynamoDB Streams feeding EventBridge for settlement delivery.

**Services in order:**
1. SQS queue (accelya-m2-learner-cancellation-queue)
2. Lambda (accelya-m2-learner-refund-processor)
3. DynamoDB table (accelya-m2-learner-decisions)
4. DynamoDB Streams
5. EventBridge Pipes
6. SQS queue (accelya-m2-learner-settlement-queue)
7. Lambda (accelya-m2-learner-settlement-writer)

### Hop Tables

**Hop 1: SQS → Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (Lambda polls) |
| Sync or Async | Async, 6x visibility timeout |
| Payload | JSON: event_id, pnr, ticket_number, fields |
| IAM | Lambda role: sqs:ReceiveMessage, sqs:DeleteMessage on queue ARN |
| Failure | 3 retries, DLQ after maxReceiveCount=3 |
| correlation_id | SQS MessageAttribute, minted if absent |

**Hop 2: Lambda → DynamoDB (ticket store read)**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (GetItem) |
| Sync or Async | Sync, 1s timeout |
| Payload | Key: ticket_number; returns fare, tax, status |
| IAM | Lambda role: dynamodb:GetItem on ticket-table ARN |
| Failure | Exponential backoff 3x, then MANUAL_REVIEW |
| correlation_id | Lambda context variable |

**Hop 3: Lambda → DynamoDB (decision write)**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (PutItem) |
| Sync or Async | Sync, 1s timeout |
| Payload | PK: ticket_number, SK: event_id, decision fields |
| IAM | Lambda role: dynamodb:PutItem with condition expression |
| Failure | ConditionalCheckFailed returns cached decision; other errors retry |
| correlation_id | Stored as attribute |

**Hop 4: DynamoDB Streams → EventBridge Pipes**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (stream trigger) |
| Sync or Async | Async, stream batch |
| Payload | NEW_IMAGE with decision record |
| IAM | Pipes role: dynamodb:DescribeStream, dynamodb:GetRecords, dynamodb:GetShardIterator |
| Failure | Pipes retry with exponential backoff |
| correlation_id | In stream record |

**Hop 5: EventBridge Pipes → Settlement SQS**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (Pipes target) |
| Sync or Async | Async |
| Payload | Transformed decision JSON |
| IAM | Pipes role: sqs:SendMessage on settlement queue |
| Failure | Pipes DLQ after 3 retries |
| correlation_id | Message attribute |

**Hop 6: Settlement SQS → Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (Lambda polls) |
| Sync or Async | Async |
| Payload | Decision record for settlement team |
| IAM | Lambda role: sqs:ReceiveMessage, sqs:DeleteMessage |
| Failure | 3 retries, DLQ triggers alarm |
| correlation_id | MessageAttribute logged |

**Idempotency:** PutItem with `condition-expression="attribute_not_exists(ticket_number)"` on decisions table. Key: ticket_number. Second cancellation reads existing decision, returns it without new refund.

**Risks:**
1. DynamoDB Streams shard iterator expiry (24h) could lose decisions if Pipes fails repeatedly.
2. EventBridge Pipes adds latency (seconds); settlement sees decisions delayed during peaks.

**Monthly Cost (60,000 cancellations):**
- SQS: $0.40/million requests × 0.18M = $0.07
- Lambda refund-processor: $0.20/1M requests × 60K + $0.0000166667/GB-sec × 60K × 3s × 0.512GB = $0.17
- DynamoDB decisions: $1.25/million writes × 60K + $0.25/GB-month × 0.5GB = $0.20
- DynamoDB Streams: $0.02/100K reads × 60K = $0.01
- EventBridge Pipes: $0.40/million events × 60K = $0.02
- Settlement SQS + Lambda: $0.10
- **Total: ~$0.57/month** (assumes ticket store pre-exists; 3s avg Lambda duration)

---

## Option 2: SQS → Step Functions Express → DynamoDB → S3 Settlement File

**Summary:** Step Functions orchestrates decision logic with S3 batch file for settlement.

**Services in order:**
1. SQS queue (accelya-m2-learner-cancellation-queue)
2. Lambda (accelya-m2-learner-sfn-starter)
3. Step Functions Express (accelya-m2-learner-refund-workflow)
4. Lambda (accelya-m2-learner-rule-engine)
5. DynamoDB (decisions + ticket store)
6. EventBridge Scheduler (hourly)
7. Lambda (accelya-m2-learner-settlement-batcher)
8. S3 bucket (accelya-m2-learner-settlement)

### Hop Tables

**Hop 1: SQS → Starter Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull |
| Sync or Async | Async, 30s visibility |
| Payload | Cancellation event JSON |
| IAM | Lambda: sqs:ReceiveMessage, sqs:DeleteMessage on queue |
| Failure | 3 retries, DLQ |
| correlation_id | SQS MessageAttribute |

**Hop 2: Lambda → Step Functions**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (StartSyncExecution) |
| Sync or Async | Sync, 5min timeout |
| Payload | Event JSON with correlation_id |
| IAM | Lambda: states:StartSyncExecution on state-machine ARN |
| Failure | Execution failure returns error, Lambda retries |
| correlation_id | Execution input |

**Hop 3: Step Functions → Rule Engine Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (Task state) |
| Sync or Async | Sync, 10s timeout |
| Payload | Event + ticket data |
| IAM | SFN role: lambda:InvokeFunction with aws:SourceArn condition |
| Failure | Task retry 2x, Catch to MANUAL_REVIEW |
| correlation_id | Task input field |

**Hop 4: Rule Engine → DynamoDB**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (PutItem) + Pull (GetItem) |
| Sync or Async | Sync |
| Payload | Ticket read, decision write |
| IAM | Lambda: dynamodb:GetItem, dynamodb:PutItem with condition |
| Failure | Conditional write returns cached; other errors propagate |
| correlation_id | Attribute in decision record |

**Hop 5: EventBridge Scheduler → Batcher Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (cron hourly) |
| Sync or Async | Async |
| Payload | Trigger event |
| IAM | Scheduler role: lambda:InvokeFunction |
| Failure | Scheduler retries 2x, CloudWatch alarm |
| correlation_id | N/A (batch job) |

**Hop 6: Batcher Lambda → S3**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (PutObject) |
| Sync or Async | Sync |
| Payload | NDJSON file: one decision per line |
| IAM | Lambda: s3:PutObject, dynamodb:Query on decisions table |
| Failure | Lambda retry 3x, file versioning captures |
| correlation_id | Each line includes correlation_id |

**Idempotency:** DynamoDB PutItem with `attribute_not_exists(ticket_number)`. Step Functions execution idempotency token = event_id prevents duplicate workflows.

**Risks:**
1. Hourly batch means settlement sees decisions with up to 60min delay.
2. Batcher Lambda failure loses an hour of decisions unless DynamoDB Query checkpoint is stored.

**Monthly Cost:**
- SQS: $0.07
- Lambda starter + rule-engine: $0.25
- Step Functions Express: $1.00/million requests × 60K = $0.06
- DynamoDB: $0.20
- EventBridge Scheduler: $1.00/million invocations × 720 = $0.001
- Lambda batcher: $0.0000166667/GB-sec × 720 × 10s × 1GB = $0.12
- S3: $0.023/GB × 0.1GB = $0.002
- **Total: ~$0.70/month**

---

## Option 3: API Gateway → Lambda → DynamoDB → SQS FIFO → Settlement Lambda

**Summary:** Synchronous API with FIFO queue guaranteeing per-ticket ordering and settlement delivery.

**Services in order:**
1. API Gateway REST (accelya-m2-learner-api)
2. Lambda (accelya-m2-learner-refund-api)
3. DynamoDB (ticket store + decisions)
4. SQS FIFO (accelya-m2-learner-settlement.fifo)
5. Lambda (accelya-m2-learner-settlement-processor)
6. DynamoDB (settlement_log table)

### Hop Tables

**Hop 1: API Gateway → Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (proxy integration) |
| Sync or Async | Sync, 29s timeout |
| Payload | POST /refund with cancellation JSON |
| IAM | API Gateway: lambda:InvokeFunction with aws:SourceArn |
| Failure | 500 error, client retries with idempotency |
| correlation_id | Header X-Correlation-Id or minted |

**Hop 2: Lambda → DynamoDB (ticket read)**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (GetItem) |
| Sync or Async | Sync, 1s |
| Payload | ticket_number key |
| IAM | Lambda: dynamodb:GetItem on ticket-table |
| Failure | 3 retries, return 503 |
| correlation_id | Lambda context |

**Hop 3: Lambda → DynamoDB (decision write)**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (PutItem) |
| Sync or Async | Sync, 1s |
| Payload | Decision record with PK=ticket_number |
| IAM | Lambda: dynamodb:PutItem with condition |
| Failure | ConditionalCheckFailed returns cached; else 500 |
| correlation_id | Stored attribute |

**Hop 4: Lambda → SQS FIFO**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (SendMessage) |
| Sync or Async | Sync, 1s |
| Payload | Decision JSON for settlement |
| IAM | Lambda: sqs:SendMessage on FIFO queue |
| Failure | 3 retries, Lambda returns 500 if fails |
| correlation_id | MessageAttribute; MessageGroupId=ticket_number ensures ordering |

**Hop 5: SQS FIFO → Settlement Lambda**

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (Lambda polls) |
| Sync or Async | Async |
| Payload | Decision record |
| IAM | Lambda: sqs:ReceiveMessage, sqs:DeleteMessage |
| Failure | 3 retries, DLQ, CloudWatch alarm |
| correlation_id | MessageAttribute |

**Hop 6: Settlement Lambda → DynamoDB (settlement_log)**

| Question | Answer |
|----------|--------|
| Push or Pull | Push (PutItem) |
| Sync or Async | Sync |
| Payload | Decision with delivered_at timestamp |
| IAM | Lambda: dynamodb:PutItem on settlement_log |
| Failure | 3 retries, DLQ if all fail |
| correlation_id | Attribute |

**Idempotency:** DynamoDB conditional write on ticket_number. API accepts idempotency key in header; Lambda checks decisions table first.

**Risks:**
1. API Gateway 29s timeout may be hit during DynamoDB throttling, causing client retries.
2. FIFO queue throughput limited to 300 TPS per MessageGroupId (ticket_number); hot tickets block.

**Monthly Cost:**
- API Gateway: $3.50/million requests × 60K = $0.21
- Lambda refund-api: $0.20
- DynamoDB: $0.25
- SQS FIFO: $0.50/million requests × 0.18M = $0.09
- Lambda settlement: $0.15
- **Total: ~$0.90/month**

---

## Comparison Table

| Criterion | Option 1 (Streams) | Option 2 (Step Functions) | Option 3 (API FIFO) |
|-----------|-------------------|--------------------------|---------------------|
| **Per-ticket ordering** | No (parallel Lambda) |

_[answer cut off at the token limit: score what is here and note it as a finding]_
