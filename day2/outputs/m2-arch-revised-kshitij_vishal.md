# Refund decision architecture - revised (kshitij123)

**Status:** Proposed, awaiting HITL review (`docs/HITL_REVIEW_TEMPLATE.md`)
**Supersedes:** Option 3 in `m2-arch-variants-kshitij123.md`
**Region:** us-east-1 | **Runtime:** Python 3.12 | **IaC:** AWS SAM

This document fixes every defect raised in the critical review of Option 3 and in the `AGENTS.md` compliance review.
Section 14 maps each defect to the section that resolves it.

---

## 1. Requirements (source-traced)

| ID | Requirement | Source |
|---|---|---|
| R1 | Every cancellation event gets a decision: APPROVE / REJECT / MANUAL_REVIEW | Prompt - context |
| R2 | Settlement team sees **every** decision within 5 minutes, via CloudWatch dashboard or DynamoDB query; no BI tool | Prompt - context, non-goals |
| R3 | ~2,000 events/day; peaks of 50/min for up to 2 hours | Prompt - volume |
| R4 | Strict ordering not required | Prompt - ordering |
| R5 | Idempotent by `event_id` (same event may arrive twice) | Prompt - ordering |
| R6 | A second cancellation for the same `ticket_number` must not refund twice | Prompt - ordering |
| R7 | Example: fare_class K, scheduled, no_show false, 4120.00 -> APPROVE, R-SAVER, 3090.00 | Prompt - examples |
| R8 | No Kinesis, MSK, EC2 or servers | Prompt - non-goals |
| R9 | Never log passenger names, emails, fare amounts, payloads or raw exception messages | Prompt, AGENTS.md, LOGGING_CONTRACT.md |
| R10 | Log lines follow `docs/logging-contract.json` v1.1 (required keys, allowed keys only) | AGENTS.md |
| R11 | Resource names start `accelya-m2-kshitij123-` | AGENTS.md |
| R12 | IAM: named actions on ARN-scoped resources; no `*` | AGENTS.md |
| R13 | Money is `Decimal`, `ROUND_HALF_UP`, never float | AGENTS.md |
| R14 | Every error path explicit: specific exception, ERROR with `boundary` and `error_type` | AGENTS.md |
| R15 | Config from environment variables; no secrets or account ids in code | AGENTS.md |
| R16 | Six service-boundary questions answered for every hop | AGENTS.md, `docs/service-boundary-6q.md` |
| R17 | Sandbox: ≤10 Lambda functions for the course, memory ≤2048 MB | AGENTS.md |

## 2. Open questions (must be answered before build)

These are **not** assumed away. The design takes the stated safe default until the business answers.

| # | Question | Safe default in this design |
|---|---|---|
| Q1 | Who is the producer, and can it set SQS message attributes (`correlation_id`, `contract_version`)? Same or another account? | Producer in same account, sends to SQS with attributes. If it can only emit to EventBridge, add an EventBridge rule -> SQS target (no other change). |
| Q2 | Does a second cancellation after a **REJECT** count as a "second refund" risk? | Ticket guard is taken only for APPROVE and MANUAL_REVIEW (the decisions that can lead to money moving). A ticket previously REJECTED is re-evaluated. |
| Q3 | Full refund rule table (classes, statuses, percentages). Only R-SAVER is given. | Only R-SAVER implemented as specified by the example. Anything unmatched -> MANUAL_REVIEW with `refund_rule_id = R-NORULE`. |
| Q4 | `fare_amount` has no currency field. Single currency? | Amount stored as received; currency flagged to producer team. No conversion. |
| Q5 | Where should alarms notify (email, chat, on-call)? | Alarms visible on the dashboard only. Adding an alarm action is a one-line change once a channel is named. |

## 3. Architecture

```
 Producer (Q1)
     │  SendMessage (attrs: correlation_id, contract_version)
     ▼
 ┌─────────────────────────────────────┐      maxReceiveCount=5     ┌──────────────────────────────┐
 │ SQS Standard                        │ ─────────────────────────▶ │ SQS DLQ (Standard)           │
 │ accelya-m2-kshitij123-cancel-queue  │                            │ accelya-m2-kshitij123-cancel-dlq│
 └─────────────────────────────────────┘                            └──────────────────────────────┘
     │  Event source mapping (batch 10, ReportBatchItemFailures)             ▲ SendMessage (quarantine
     ▼                                                                        │ of unidentifiable messages)
 ┌─────────────────────────────────────┐ ────────────────────────────────────┘
 │ Lambda accelya-m2-kshitij123-refund-decider │
 │ validate → rule → Decimal → transact write  │
 └─────────────────────────────────────┘
     │ TransactWriteItems                      │ JSON log lines (contract v1.1)
     ▼                                         ▼
 ┌──────────────────────────────┐     ┌────────────────────────────────────────┐
 │ DynamoDB (on-demand)         │     │ CloudWatch Logs (explicit log group)   │
 │ EVENT#  item  (decision)     │     │   └─ Metric filters → RefundDecisions  │
 │ TICKET# item  (refund guard) │     │                       ProcessingErrors │
 │ GSI1: settlement_date        │     └────────────────────────────────────────┘
 └──────────────────────────────┘                         │
     ▲ Query (read-only role)                             ▼
 Settlement team                               CloudWatch dashboard + alarms
```

**Services in order:** Producer → SQS Standard (+ DLQ) → Lambda → DynamoDB; Lambda → CloudWatch Logs → metric filters → dashboard/alarms.

**Lambda count:** 1 (sandbox budget of 10 respected).

### Why these choices

| Decision | Reason |
|---|---|
| **SQS Standard, not FIFO** | R4 says ordering is not required. FIFO dedup is only 5 minutes, so DynamoDB must enforce R5 anyway. FIFO adds head-of-line blocking per message group and caps concurrency at the number of active groups. |
| **No SNS** | SNS cannot deliver to CloudWatch Logs, and nothing else consumes it. Removing it removes a service, a role and a silent-drop failure path ("no speculative abstraction"). |
| **DynamoDB conditional transaction is the only idempotency control** | One mechanism, atomic, covers both R5 (event) and R6 (ticket) and closes the check-then-write race. |
| **Metric filters, not EMF or PutMetricData** | EMF lines carry `_aws` and metric keys that are not in the logging contract, so `check_logs.py` would reject them. `PutMetricData` requires `Resource: "*"`, which breaks R12. Metric filters derive metrics from contract-compliant log lines with no code and no IAM. |
| **Explicit log group and explicit role** | SAM's default `AWSLambdaBasicExecutionRole` uses `Resource: "*"` (breaks R12) and creates log groups with no retention. |

## 4. Resources (R11)

| Logical | Physical name |
|---|---|
| Queue | `accelya-m2-kshitij123-cancel-queue` |
| DLQ | `accelya-m2-kshitij123-cancel-dlq` |
| Function | `accelya-m2-kshitij123-refund-decider` |
| Log group | `/aws/lambda/accelya-m2-kshitij123-refund-decider` |
| Table | `accelya-m2-kshitij123-refund-decisions` |
| Function role | `accelya-m2-kshitij123-refund-decider-role` |
| Settlement read role | `accelya-m2-kshitij123-settlement-reader` |
| Dashboard | `accelya-m2-kshitij123-refunds` |
| Log `service` value | `accelya-m2-kshitij123-refund` (matches contract pattern) |

## 5. Event contract (hop 1 payload)

Message body (JSON), owned and versioned by the producer team. Synthetic example:

```json
{"event_id": "evt-1002", "pnr": "LM4K8D", "ticket_number": "125-0000000001", "fare_class": "K",
 "departure_status": "scheduled", "no_show_flag": false, "fare_amount": "4120.00"}
```

Message attributes: `correlation_id` (String), `contract_version` (String, `1.0`).

### Validation (inside Lambda, before any write)

| Field | Rule (aligned with logging-contract value rules) | On failure |
|---|---|---|
| body | parses as JSON object | quarantine (no `event_id` possible) |
| `event_id` | `^[A-Za-z0-9-]{1,40}$` | quarantine |
| `ticket_number` | `^\d{3}-\d{10}$` | MANUAL_REVIEW, `R-INVALIDINPUT` |
| `pnr` | `^[A-Z0-9]{6}$` | MANUAL_REVIEW, `R-INVALIDINPUT` |
| `fare_class` | `^[A-Z]$` | MANUAL_REVIEW, `R-INVALIDINPUT` |
| `departure_status` | non-empty string; values other than those in the rule table fall through to R-NORULE | - |
| `no_show_flag` | JSON boolean (not `"false"` string) | MANUAL_REVIEW, `R-INVALIDINPUT` |
| `fare_amount` | string parsing to `Decimal` > 0, max 2 dp | MANUAL_REVIEW, `R-INVALIDINPUT` |
| `contract_version` attr | major version `1` | MANUAL_REVIEW, `R-INVALIDINPUT` |

**Rationale:** a bad field is a business outcome (someone must look at it) and becomes a visible MANUAL_REVIEW decision instead of
burning retries into the DLQ. Only messages that cannot be identified at all are quarantined.

## 6. Decision logic

```python
from decimal import Decimal, ROUND_HALF_UP

RULE_VERSION = os.environ["RULE_VERSION"]          # e.g. "1.0"
CENT = Decimal("0.01")

# Only the rule given by the prompt example (Q3). Order matters: first match wins.
RULES = [
    # (rule_id,  fare_class, departure_status, no_show_flag, decision,  refund_pct)
    ("R-SAVER",  "K",        "scheduled",      False,        "APPROVE", Decimal("0.75")),
]

def decide(evt):
    for rule_id, fc, status, no_show, decision, pct in RULES:
        if (evt.fare_class, evt.departure_status, evt.no_show_flag) == (fc, status, no_show):
            refund = (evt.fare_amount * pct).quantize(CENT, rounding=ROUND_HALF_UP)
            return decision, rule_id, refund
    return "MANUAL_REVIEW", "R-NORULE", Decimal("0.00")
```

- Body parsed with `json.loads(body, parse_float=Decimal)`; `fare_amount` converted with `Decimal(str)` (R13).
- Check: `4120.00 × 0.75 = 3090.00` (R7), covered by a unit test.

## 7. Data model (DynamoDB, on-demand, PITR on, deletion protection on)

Single table, partition key `pk` (String), no sort key.

**EVENT item** - one per event, the decision record:

| Attribute | Example (synthetic) |
|---|---|
| `pk` | `EVENT#evt-1002` |
| `event_id`, `ticket_number`, `pnr`, `fare_class`, `departure_status`, `no_show_flag` | from payload |
| `fare_amount`, `refund_amount` | `Decimal("4120.00")`, `Decimal("3090.00")` |
| `decision`, `refund_rule_id`, `rule_version` | `APPROVE`, `R-SAVER`, `1.0` |
| `decided_at` | `2026-11-25T10:15:02.123Z` |
| `settlement_date` | `2026-11-25` (UTC date of decision) |
| `correlation_id`, `sqs_message_id` | traceability |
| `duplicate_of_event_id` | only on R-DUPTICKET rejections |
| `gsi1pk` / `gsi1sk` | `DECISION#2026-11-25` / `2026-11-25T10:15:02.123Z#evt-1002` |

**TICKET item** - the refund guard (R6), only written for APPROVE / MANUAL_REVIEW (Q2):

| Attribute | Example |
|---|---|
| `pk` | `TICKET#125-0000000001` |
| `first_event_id`, `decision`, `decided_at` | `evt-1002`, `APPROVE`, ... |

**GSI1** (`gsi1pk` HASH, `gsi1sk` RANGE, projection ALL): sparse - only EVENT items carry it.
Settlement query: "all decisions for 2026-11-25, newest first" = one `Query` on `gsi1pk = DECISION#2026-11-25`, `ScanIndexForward=false`.
Partitioned by day, not by the 3-value `decision`, so no hot key and one query per day.

## 8. Write path and error handling (R5, R6, R14)

### 8.1 Transaction

```
TransactWriteItems(
  Put EVENT#<event_id>      ConditionExpression attribute_not_exists(pk)   ReturnValuesOnConditionCheckFailure ALL_OLD
  Put TICKET#<ticket_number> ConditionExpression attribute_not_exists(pk)  ReturnValuesOnConditionCheckFailure ALL_OLD   (only if decision ∈ {APPROVE, MANUAL_REVIEW})
)
```

There is no prior read. The condition is the check, so two concurrent invocations cannot both win.

### 8.2 Outcome matrix (per SQS record)

| Situation | Detected by | Action | SQS outcome | Log (level, message, extra keys) |
|---|---|---|---|---|
| Success | transaction OK | - | ack | INFO `cancellation.decided` (`decision`, `refund_rule_id`) |
| Same `event_id` already processed (redelivery, producer retry, DLQ replay, retry after timeout-after-write) | `TransactionCanceledException`, reason[0] = `ConditionalCheckFailed` | none; if old item differs on business fields → WARNING | ack | INFO `cancellation.duplicate_event` / WARNING `cancellation.event_id_conflict` |
| Ticket already refunded or under review by another event | reason[1] = `ConditionalCheckFailed` | single conditional `PutItem` of EVENT item with `REJECT`, `R-DUPTICKET`, `refund_amount 0.00`, `duplicate_of_event_id` from ALL_OLD | ack | WARNING `cancellation.duplicate_ticket` |
| That fallback put hits an existing EVENT item | `ConditionalCheckFailedException` | none | ack | INFO `cancellation.duplicate_event` |
| Concurrent transaction on same ticket | reason = `TransactionConflict` | retry | batch item failure | WARNING `cancellation.retry` (`error_type`, `attempt`) |
| Throttling (`ProvisionedThroughputExceededException`, `ThrottlingException`, `RequestLimitExceeded`) | `ClientError` code | retry | batch item failure | WARNING `cancellation.retry` (`error_code`, `attempt`) |
| Field validation fails, `event_id` known | validator | write MANUAL_REVIEW `R-INVALIDINPUT` through the normal transaction | ack | WARNING `cancellation.invalid_input` (`error_type`) |
| Body not JSON / no valid `event_id` | validator | `SendMessage` original body + attrs to DLQ | ack | ERROR `cancellation.quarantined` (`error_type=InvalidEnvelope`, `message_id`) |
| Any other `ClientError` | `botocore.exceptions.ClientError` | retry | batch item failure | ERROR `dynamodb.write_failed` (`error_type=ClientError`, `error_code`) |
| Unexpected exception | final `except Exception` | retry | batch item failure | ERROR `cancellation.failed` (`error_type=type(e).__name__`), never `str(e)` |
| Retries exhausted (5 receives) | SQS redrive | moves to DLQ | - | DLQ alarm fires (section 11) |

`attempt` = `ApproximateReceiveCount` attribute. The handler returns `{"batchItemFailures": [{"itemIdentifier": message_id}, ...]}`.

### 8.3 Timeouts and SDK retries (six-question #2)

- boto3 `Config(connect_timeout=2, read_timeout=5, retries={"mode": "standard", "max_attempts": 3})`.
- Lambda timeout 30 s. Queue visibility 180 s (≥ 6 × function timeout, AWS guidance).
- Batch of 10 at ~50 ms per record is well under 30 s.

## 9. Six service-boundary questions (R16)

```
Hop 1: Producer -> SQS cancel-queue
1 Push/pull : Push. Producer calls sqs:SendMessage.
2 Sync/async: Sync for the producer (SendMessage returns after durable store, SDK timeout 5 s); async for processing.
3 Payload   : Section 5 body + attrs correlation_id, contract_version=1.0. Producer team owns and versions it;
              additive fields are backward compatible; a major bump needs a new handler path.
4 Role      : Producer principal (Q1): sqs:SendMessage on arn:aws:sqs:us-east-1:<acct>:accelya-m2-kshitij123-cancel-queue only.
5 Failure   : SendMessage error -> producer retries with the SAME event_id (safe: hop 3 is idempotent).
6 Corr. ID  : Message attribute correlation_id (set by producer; minted by Lambda as c-<8 hex> if absent).
```

```
Hop 2: SQS cancel-queue -> Lambda refund-decider
1 Push/pull : Pull. Lambda event source mapping long-polls the queue.
2 Sync/async: Async to the producer; the ESM invokes Lambda synchronously, timeout 30 s, batch ≤10, batching window 5 s,
              MaximumConcurrency 5.
3 Payload   : SQS event (Records[].body, messageAttributes, messageId, attributes.ApproximateReceiveCount). AWS owns it.
4 Role      : Function role: sqs:ReceiveMessage, sqs:DeleteMessage, sqs:GetQueueAttributes on the queue ARN only.
5 Failure   : ReportBatchItemFailures -> only failed records reappear after visibility 180 s; after 5 receives redrive to DLQ.
6 Corr. ID  : Read from messageAttributes.correlation_id; written as correlation_id on every log line and on the DynamoDB item.
```

```
Hop 3: Lambda -> DynamoDB refund-decisions
1 Push/pull : Push. Lambda calls TransactWriteItems / PutItem.
2 Sync/async: Sync. connect 2 s, read 5 s, 3 SDK attempts (standard mode).
3 Payload   : Section 7 items. This service owns the schema; new attributes are additive.
4 Role      : dynamodb:PutItem on arn:aws:dynamodb:us-east-1:<acct>:table/accelya-m2-kshitij123-refund-decisions
              (TransactWriteItems is authorised per contained action).
5 Failure   : Section 8.2 matrix. Conditional failures are business outcomes, not errors. Transient errors -> batch item failure.
6 Corr. ID  : Stored as correlation_id attribute on the EVENT item.
```

```
Hop 4: Lambda -> CloudWatch Logs (and metric filters -> metrics)
1 Push/pull : Push. Lambda runtime ships stdout to the log group; metric filters evaluate on ingest.
2 Sync/async: Async (runtime buffers; never blocks the handler).
3 Payload   : One JSON object per line, logging-contract v1.1, ≤2 KB. Keys: required six + event_id, ticket_number, pnr,
              fare_class, decision, refund_rule_id, attempt, message_id, error_type, error_code. No amounts, no body.
4 Role      : logs:CreateLogStream, logs:PutLogEvents on the explicit log group ARN (+ :log-stream:*). No CreateLogGroup needed.
5 Failure   : Platform-managed. Lost logs do not lose decisions (DynamoDB is the record of truth).
6 Corr. ID  : correlation_id key on every line.
```

```
Hop 5: Lambda -> SQS DLQ (quarantine)  and  SQS queue -> DLQ (redrive)
1 Push/pull : Push (Lambda SendMessage for unidentifiable messages; SQS service for redrive).
2 Sync/async: Sync SendMessage, 5 s timeout; redrive is internal to SQS.
3 Payload   : Original body and attributes unchanged, plus attribute quarantine_reason (quarantine only).
4 Role      : Function role: sqs:SendMessage on the DLQ ARN only. Redrive needs no role.
5 Failure   : If quarantine SendMessage fails -> batch item failure -> normal redrive puts it in the DLQ anyway.
              DLQ retention 14 days; replay with SQS redrive-to-source after the fix (safe: hop 3 is idempotent).
6 Corr. ID  : Preserved in message attributes.
```

```
Hop 6: Settlement team -> DynamoDB GSI1 (and -> dashboard)
1 Push/pull : Pull. Team queries on demand / opens dashboard.
2 Sync/async: Sync Query.
3 Payload   : Section 7 EVENT item (projection ALL). Amounts visible here, never in logs.
4 Role      : accelya-m2-kshitij123-settlement-reader: dynamodb:Query on .../table/accelya-m2-kshitij123-refund-decisions/index/gsi1
              only; cloudwatch:GetDashboard on the dashboard ARN.
5 Failure   : Read-only; retry on throttle.
6 Corr. ID  : correlation_id attribute lets a decision be joined to its log lines.
```

## 10. IAM (R12)

Function role, inline policy (SAM substitutes ARNs; no account id in code):

```yaml
Policies:
  - PolicyName: refund-decider
    PolicyDocument:
      Version: "2012-10-17"
      Statement:
        - Sid: ConsumeQueue
          Effect: Allow
          Action: [sqs:ReceiveMessage, sqs:DeleteMessage, sqs:GetQueueAttributes]
          Resource: !GetAtt CancelQueue.Arn
        - Sid: Quarantine
          Effect: Allow
          Action: [sqs:SendMessage]
          Resource: !GetAtt CancelDlq.Arn
        - Sid: WriteDecisions
          Effect: Allow
          Action: [dynamodb:PutItem]
          Resource: !GetAtt DecisionsTable.Arn
        - Sid: WriteLogs
          Effect: Allow
          Action: [logs:CreateLogStream, logs:PutLogEvents]
          Resource: !Sub "${RefundLogGroup.Arn}:log-stream:*"
```

Note: verify in the sandbox whether `ReturnValuesOnConditionCheckFailure: ALL_OLD` needs `dynamodb:GetItem`. If it does,
add it on the table ARN only.

## 11. Observability and settlement visibility (R2)

### Log lines (contract v1.1, synthetic values)

```json
{"ts":"2026-11-25T10:15:02.123Z","level":"INFO","service":"accelya-m2-kshitij123-refund","correlation_id":"c-7f3a91",
 "boundary":"sqs->lambda","message":"cancellation.received","event_id":"evt-1002","message_id":"0f1e2d3c-0000-0000-0000-000000000000","attempt":1}
{"ts":"2026-11-25T10:15:02.180Z","level":"INFO","service":"accelya-m2-kshitij123-refund","correlation_id":"c-7f3a91",
 "boundary":"lambda->dynamodb","message":"cancellation.decided","event_id":"evt-1002","ticket_number":"125-0000000001",
 "fare_class":"K","decision":"APPROVE","refund_rule_id":"R-SAVER"}
{"ts":"2026-11-25T10:15:03.010Z","level":"ERROR","service":"accelya-m2-kshitij123-refund","correlation_id":"c-1b2c3d",
 "boundary":"lambda->dynamodb","message":"dynamodb.write_failed","event_id":"evt-1003","error_type":"ClientError",
 "error_code":"InternalServerError","attempt":2}
```

All are validated in CI with `python3 day2/scripts/check_logs.py`.

### Metric filters (namespace `Accelya/M2/Refunds`)

| Metric | Filter pattern | Dimension |
|---|---|---|
| `RefundDecisions` | `{ $.message = "cancellation.decided" }` | `decision` = `$.decision` |
| `DuplicateTickets` | `{ $.message = "cancellation.duplicate_ticket" }` | - |
| `ProcessingErrors` | `{ $.level = "ERROR" }` | - |

R-DUPTICKET and R-INVALIDINPUT outcomes also emit `cancellation.decided`, so `RefundDecisions` counts every decision.

### Dashboard `accelya-m2-kshitij123-refunds`

1. `RefundDecisions` by decision, 1-minute period.
2. Logs Insights table (no amounts):
   `fields ts, event_id, ticket_number, decision, refund_rule_id | filter message = "cancellation.decided" | sort ts desc | limit 100`
3. Queue `ApproximateAgeOfOldestMessage`, DLQ `ApproximateNumberOfMessagesVisible`.
4. Lambda `Errors`, `Throttles`, `Duration` p99; `ProcessingErrors`.

### Alarms (action pending Q5)

| Alarm | Condition | Why |
|---|---|---|
| DLQ not empty | DLQ `ApproximateNumberOfMessagesVisible` > 0 for 1 × 1 min | A decision is missing from the settlement view (R2) |
| Backlog ageing | Queue `ApproximateAgeOfOldestMessage` > 120 s for 2 × 1 min | Leaves headroom before the 5-minute visibility target |
| Processing errors | `ProcessingErrors` > 0 for 5 min | Explicit error path is firing |

### 5-minute visibility budget

Queue wait < 10 s (batch window 5 s) + processing < 1 s → item queryable in DynamoDB in seconds. Metric filter → metric ≈ 1 min.
The backlog alarm at 120 s protects the 5-minute target.

## 12. SAM outline (R11, R15)

```yaml
AWSTemplateFormatVersion: "2010-09-09"
Transform: AWS::Serverless-2016-10-31
Parameters:
  Learner: { Type: String, Default: kshitij123 }
  RuleVersion: { Type: String, Default: "1.0" }

Resources:
  CancelDlq:
    Type: AWS::SQS::Queue
    Properties:
      QueueName: !Sub accelya-m2-${Learner}-cancel-dlq
      MessageRetentionPeriod: 1209600        # 14 days
      SqsManagedSseEnabled: true

  CancelQueue:
    Type: AWS::SQS::Queue
    Properties:
      QueueName: !Sub accelya-m2-${Learner}-cancel-queue
      VisibilityTimeout: 180                 # >= 6 x function timeout
      MessageRetentionPeriod: 345600         # 4 days
      SqsManagedSseEnabled: true
      RedrivePolicy:
        deadLetterTargetArn: !GetAtt CancelDlq.Arn
        maxReceiveCount: 5

  DecisionsTable:
    Type: AWS::DynamoDB::Table
    Properties:
      TableName: !Sub accelya-m2-${Learner}-refund-decisions
      BillingMode: PAY_PER_REQUEST
      DeletionProtectionEnabled: true
      PointInTimeRecoverySpecification: { PointInTimeRecoveryEnabled: true }
      AttributeDefinitions:
        - { AttributeName: pk,     AttributeType: S }
        - { AttributeName: gsi1pk, AttributeType: S }
        - { AttributeName: gsi1sk, AttributeType: S }
      KeySchema:
        - { AttributeName: pk, KeyType: HASH }
      GlobalSecondaryIndexes:
        - IndexName: gsi1
          KeySchema:
            - { AttributeName: gsi1pk, KeyType: HASH }
            - { AttributeName: gsi1sk, KeyType: RANGE }
          Projection: { ProjectionType: ALL }

  RefundLogGroup:
    Type: AWS::Logs::LogGroup
    Properties:
      LogGroupName: !Sub /aws/lambda/accelya-m2-${Learner}-refund-decider
      RetentionInDays: 30

  RefundFunctionRole:
    Type: AWS::IAM::Role
    Properties:
      RoleName: !Sub accelya-m2-${Learner}-refund-decider-role
      AssumeRolePolicyDocument:
        Version: "2012-10-17"
        Statement:
          - Effect: Allow
            Principal: { Service: lambda.amazonaws.com }
            Action: sts:AssumeRole
      # Policies: see section 10

  RefundFunction:
    Type: AWS::Serverless::Function
    DependsOn: RefundLogGroup
    Properties:
      FunctionName: !Sub accelya-m2-${Learner}-refund-decider
      Runtime: python3.12
      Handler: app.handler
      MemorySize: 256
      Timeout: 30
      Role: !GetAtt RefundFunctionRole.Arn
      Environment:
        Variables:
          DECISIONS_TABLE: !Ref DecisionsTable
          DLQ_URL: !Ref CancelDlq
          SERVICE_NAME: !Sub accelya-m2-${Learner}-refund
          RULE_VERSION: !Ref RuleVersion
      Events:
        Cancellations:
          Type: SQS
          Properties:
            Queue: !GetAtt CancelQueue.Arn
            BatchSize: 10
            MaximumBatchingWindowInSeconds: 5
            FunctionResponseTypes: [ReportBatchItemFailures]
            ScalingConfig: { MaximumConcurrency: 5 }

  DecisionsMetricFilter:
    Type: AWS::Logs::MetricFilter
    Properties:
      LogGroupName: !Ref RefundLogGroup
      FilterPattern: '{ $.message = "cancellation.decided" }'
      MetricTransformations:
        - MetricNamespace: Accelya/M2/Refunds
          MetricName: RefundDecisions
          MetricValue: "1"
          Dimensions:
            - { Key: decision, Value: $.decision }
  # + DuplicateTickets / ProcessingErrors filters, 3 alarms, dashboard, settlement-reader role
```

## 13. Failure scenarios and recovery

| Scenario | Behaviour | Decision lost? | Double refund? |
|---|---|---|---|
| Same event delivered twice (any time gap) | 2nd hits EVENT condition → ack | No | No |
| Two events for same ticket, processed concurrently | One transaction wins; other gets ConditionalCheckFailed or TransactionConflict → retry → R-DUPTICKET REJECT | No | No |
| Lambda times out after DynamoDB write | Redelivered → duplicate_event → ack | No | No |
| DynamoDB throttled during disruption peak | Batch item failure → retried after 180 s; 5 attempts ≈ 15 min before DLQ | No | No |
| Malformed field (e.g. `no_show_flag: "false"`) | MANUAL_REVIEW `R-INVALIDINPUT`, visible to settlement | No | No |
| Unparseable body | Quarantined to DLQ, ERROR log, DLQ alarm | Held in DLQ (14 days) | No |
| Bad deploy (every invoke fails) | Errors alarm + backlog alarm; queue holds 4 days; roll back with SAM; DLQ replay is idempotent | No (if fixed within retention) | No |
| Same `event_id`, different content | Original kept; WARNING `cancellation.event_id_conflict` | No | No |
| Peak 50/min for 2 h (~6,000 events) | < 1 msg/s; MaximumConcurrency 5 is ample | No | No |
| Region outage | **Out of scope** - no multi-region requirement stated. PITR protects data, not availability | Delayed | No |

## 14. Traceability: review defects → resolution

### Critical review of Option 3

| Defect | Resolution |
|---|---|
| C1 ticket-level double refund | §7 TICKET item, §8.1 transaction, §8.2 R-DUPTICKET |
| C2 BatchWriteItem has no conditions | §8.1 TransactWriteItems / conditional PutItem only |
| C3 check-then-write race | §8.1 no prior read; condition is the check |
| C4 SNS → CloudWatch Logs does not exist | §3 SNS removed; §11 metric filters + dashboard |
| H1 FIFO unjustified | §3 SQS Standard |
| H2 DLQ = invisible decision | §8.2 invalid input → MANUAL_REVIEW; §11 DLQ alarm; §13 replay |
| H3 no input validation / poison messages | §5 validation table |
| H4 retry after successful write | §8.2 duplicate_event = ack; no dual write |
| H5 amounts in logs | §9 hop 4, §11 query without amounts |
| M1 no partial-batch handling | §9 hop 2, §12 `ReportBatchItemFailures` |
| M2 visibility / redrive | §8.3, §12 (180 s, maxReceiveCount 5) |
| M3 rule engine unspecified | §6 rule table + `rule_version`; Q3 |
| M4 money handling | §6 Decimal, ROUND_HALF_UP |
| M5 IAM undefined; no settlement principal | §10, §9 hop 6 |
| M6 producer assumed | Q1, §9 hop 1 |
| L1 GSI on `decision` | §7 GSI1 on `settlement_date` |
| L2 correlation ID | §9 hop 1–6 correlation_id attribute |
| L3 inconsistent cost | §15 single model with formulas |
| L4 biased comparison | §3 rationale states FIFO/SNS trade-offs, not cost |

### AGENTS.md review

| # | Defect | Resolution |
|---|---|---|
| 1 | SNS hop logs message body | SNS removed; §11 log lines |
| 2 | `refund_amount` in Logs Insights query | §11 query uses contract keys only |
| 3 | SNS error swallowed | SNS removed; §8.2 every path classified |
| 4 | SNS drops message silently | SNS removed |
| 5 | Lambda errors not classified, raw exception risk | §8.2 matrix, `type(e).__name__` only |
| 6 | Role names without actions; 3 roles for 1 function | §10 single ARN-scoped role |
| 7 | Resource naming | §4 |
| 8 | Correlation ID in body, not attribute | §5 attribute, §9 |
| 9 | Money type and rounding | §6 |
| 10 | Speculative SNS component | §3 removed |
| 11 | Six questions incomplete, hops missing | §9 six hops incl. DLQ and dashboard |
| 12 | No SAM, no env-var config | §12 |
| 13 | Step Functions logs payload (Option 2) | Not applicable - Option 2 not chosen |

## 15. Cost (us-east-1 list prices, no free tier; verify with AWS Pricing Calculator)

Volume: 2,000 × 30 = **60,000 events/month**.

| Item | Formula | $/month |
|---|---|---|
| SQS Standard | ~60k send + ~60k delete + ~650k long-poll receives (ESM pollers, 20 s waits) ≈ 0.77M × $0.40/M | 0.31 |
| Lambda requests | ≤ 60k × $0.20/M | 0.01 |
| Lambda compute | 60k × 0.3 s × 0.25 GB = 4,500 GB-s × $0.0000166667 | 0.08 |
| DynamoDB writes | per event: 2 items × 2 WRU (transactional) + 1 GSI WRU = 5 WRU; 300k × $0.625/M | 0.19 |
| DynamoDB storage + PITR | ~0.15 GB added/month × ($0.25 + $0.20) | 0.07 |
| CloudWatch Logs ingest | ~3 lines × 400 B × 60k ≈ 0.07 GB × $0.50 | 0.04 |
| Custom metrics (metric filters) | 3 decision values + DuplicateTickets + ProcessingErrors = 5 × $0.30 | 1.50 |
| Alarms | 3 × $0.10 | 0.30 |
| Dashboard | 1 × $3.00 (free if within the account's first 3) | 3.00 |
| **Total** | | **≈ $5.50** |

- **Cost driver is observability (≈ $4.80), not compute (≈ $0.70).** The dashboard and custom metrics are fixed costs that R2 requires.
- **Disruption peak:** +6,000 events ≈ +$0.07.
- **10× volume:** variable items ×10 ≈ $7 + fixed $4.80 ≈ **$12**.
- The DynamoDB on-demand price reflects the Nov 2024 reduction; confirm before sign-off.

## 16. Acceptance tests (before HITL review)

1. Example event → APPROVE, R-SAVER, `refund_amount == Decimal("3090.00")`.
2. Same event sent twice (and again after 10 min) → one EVENT item; second log `cancellation.duplicate_event`.
3. Two event_ids, same ticket_number, sent concurrently → exactly one APPROVE, one REJECT R-DUPTICKET.
4. `no_show_flag: "false"` → MANUAL_REVIEW R-INVALIDINPUT.
5. Non-JSON body → message in DLQ, ERROR `cancellation.quarantined`, DLQ alarm in ALARM.
6. Forced DynamoDB failure → only the failed record retried (`batchItemFailures`), others acked.
7. All function logs pass `python3 day2/scripts/check_logs.py`; grep for `fare_amount`/`refund_amount` in logs returns nothing.
8. Settlement-reader role: `Query` on gsi1 succeeds; `Scan`/`PutItem` denied.
9. Decision visible in GSI1 query and on dashboard within 5 minutes of SendMessage.
