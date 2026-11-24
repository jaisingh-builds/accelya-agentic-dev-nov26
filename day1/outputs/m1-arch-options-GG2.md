# M1 architecture options - GG2

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 366/2500_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, 2MB, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** 1 file per airline per day

**Must:** file kept unchanged for audit, row counts visible per airline

**Must not:**  no servers to patch, never log fare_amount or PNR lists

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.


## Bedrock answer

# Option A: S3 Event → Lambda → DynamoDB Streams → Lambda → QuickSight

**Summary:** Direct event-driven pipeline with DynamoDB as aggregation store and QuickSight for visualization.

**AWS Services in order:**
1. S3 (landing bucket)
2. Lambda (parser)
3. DynamoDB (aggregation table)
4. DynamoDB Streams
5. Lambda (notifier)
6. SNS
7. QuickSight (dashboard)

## Service Boundary Analysis

### Hop 1: S3 → Lambda (parser)

| Question | Answer |
|----------|--------|
| Push or Pull | Push (S3 Event Notification) |
| Sync or Async | Async |
| Payload shape | `{"Records":[{"s3":{"bucket":{"name":"..."},"object":{"key":"ticket_issue_AA_20240115.csv"}}}]}` |
| IAM role | Lambda execution role with `s3:GetObject` on landing bucket |
| Failure path | Lambda DLQ → SNS alert to ops; file remains in S3 for retry |
| correlation_id location | Generated as UUID in Lambda, stored in CloudWatch Logs and DynamoDB item |

### Hop 2: Lambda (parser) → DynamoDB

| Question | Answer |
|----------|--------|
| Push or Pull | Push (SDK PutItem) |
| Sync or Async | Sync |
| Payload shape | `{"airline_code":"AA","date":"2024-01-15","ticket_count":1247,"file_key":"...","correlation_id":"...","processed_at":"..."}` |
| IAM role | Same Lambda execution role with `dynamodb:PutItem` on aggregation table |
| Failure path | Lambda retries with exponential backoff; after 3 attempts → DLQ |
| correlation_id location | Item attribute in DynamoDB |

### Hop 3: DynamoDB Streams → Lambda (notifier)

| Question | Answer |
|----------|--------|
| Push or Pull | Push (stream trigger) |
| Sync or Async | Async |
| Payload shape | `{"Records":[{"eventName":"INSERT","dynamodb":{"NewImage":{"airline_code":{"S":"AA"},"ticket_count":{"N":"1247"}...}}}]}` |
| IAM role | Notifier Lambda execution role with `dynamodb:GetRecords`, `dynamodb:GetShardIterator` |
| Failure path | Stream retries with bisect-on-error; failed batches → DLQ after 24h |
| correlation_id location | Extracted from NewImage attribute |

### Hop 4: Lambda (notifier) → SNS

| Question | Answer |
|----------|--------|
| Push or Pull | Push (SDK Publish) |
| Sync or Async | Sync |
| Payload shape | `{"airline":"AA","ticket_count":1247,"date":"2024-01-15","correlation_id":"...","dashboard_url":"https://quicksight..."}` |
| IAM role | Notifier Lambda execution role with `sns:Publish` on finance topic |
| Failure path | Lambda retries; SNS delivery failures logged to CloudWatch |
| correlation_id location | Message attribute `correlation_id` |

### Hop 5: QuickSight → DynamoDB

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (scheduled refresh every 5 min) |
| Sync or Async | Sync |
| Payload shape | SQL-like query: `SELECT airline_code, date, ticket_count FROM aggregation WHERE date >= today()` |
| IAM role | QuickSight service role with `dynamodb:Scan`, `dynamodb:Query` |
| Failure path | Query timeout → stale dashboard; CloudWatch alarm on refresh failures |
| correlation_id location | Not used (aggregated view) |

## Risks
1. **DynamoDB hot partition:** All daily writes for one airline hit same partition key; mitigate with composite key `airline_code#date#file_upload_timestamp`.
2. **QuickSight refresh latency:** 5-minute refresh may miss SLA if DynamoDB scan is slow; consider SPICE dataset with incremental refresh.

---

# Option B: S3 Event → EventBridge → Step Functions → Athena → SNS

**Summary:** Orchestrated workflow using Athena for serverless SQL aggregation with EventBridge for decoupling.

**AWS Services in order:**
1. S3 (landing bucket)
2. EventBridge (custom bus)
3. Step Functions (orchestrator)
4. Lambda (Athena query launcher)
5. Athena
6. S3 (query results)
7. Lambda (result parser)
8. SNS
9. QuickSight (Athena direct query)

## Service Boundary Analysis

### Hop 1: S3 → EventBridge

| Question | Answer |
|----------|--------|
| Push or Pull | Push (S3 Event Notification to EventBridge) |
| Sync or Async | Async |
| Payload shape | `{"detail-type":"Object Created","detail":{"bucket":{"name":"..."},"object":{"key":"ticket_issue_BA_20240115.csv"}}}` |
| IAM role | S3 service principal with `events:PutEvents` |
| Failure path | EventBridge retries 24h with exponential backoff; DLQ after exhaustion |
| correlation_id location | Generated by EventBridge as `detail.request-id` |

### Hop 2: EventBridge → Step Functions

| Question | Answer |
|----------|--------|
| Push or Pull | Push (EventBridge rule target) |
| Sync or Async | Async |
| Payload shape | `{"airline":"BA","file_key":"ticket_issue_BA_20240115.csv","correlation_id":"...","bucket":"..."}` |
| IAM role | EventBridge service role with `states:StartExecution` |
| Failure path | EventBridge DLQ; Step Functions not started → manual replay from S3 |
| correlation_id location | Execution input JSON |

### Hop 3: Step Functions → Lambda (query launcher)

| Question | Answer |
|----------|--------|
| Push or Pull | Push (Task state invocation) |
| Sync or Async | Sync (Step Functions waits) |
| Payload shape | `{"file_key":"...","airline":"BA","correlation_id":"..."}` |
| IAM role | Step Functions execution role with `lambda:InvokeFunction` |
| Failure path | Lambda error → Step Functions retry 3x with backoff → Catch state → SNS alert |
| correlation_id location | Task input parameter |

### Hop 4: Lambda → Athena

| Question | Answer |
|----------|--------|
| Push or Pull | Push (SDK StartQueryExecution) |
| Sync or Async | Async (returns query_execution_id) |
| Payload shape | `{"QueryString":"SELECT COUNT(*) as ticket_count FROM \"ticket_db\".\"issues\" WHERE file_key='...'","ResultConfiguration":{"OutputLocation":"s3://results/"},"ClientRequestToken":"<correlation_id>"}` |
| IAM role | Lambda execution role with `athena:StartQueryExecution`, `glue:GetTable` |
| Failure path | Athena query fails → Lambda returns error → Step Functions Catch |
| correlation_id location | ClientRequestToken in Athena API call |

### Hop 5: Step Functions → Athena (poll)

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (Step Functions waits with GetQueryExecution) |
| Sync or Async | Sync (polling loop) |
| Payload shape | `{"QueryExecutionId":"..."}` returns `{"Status":"SUCCEEDED","ResultConfiguration":{"OutputLocation":"s3://results/correlation_id.csv"}}` |
| IAM role | Step Functions execution role with `athena:GetQueryExecution` |
| Failure path | Timeout after 5 min → Step Functions fails → SNS alert |
| correlation_id location | Embedded in S3 result key |

### Hop 6: Lambda (parser) → S3 results

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (SDK GetObject) |
| Sync or Async | Sync |
| Payload shape | CSV: `ticket_count\n1247` |
| IAM role | Lambda execution role with `s3:GetObject` on results bucket |
| Failure path | S3 error → Lambda retry → Step Functions Catch → SNS |
| correlation_id location | Extracted from S3 key path |

### Hop 7: Lambda (parser) → SNS

| Question | Answer |
|----------|--------|
| Push or Pull | Push (SDK Publish) |
| Sync or Async | Sync |
| Payload shape | `{"airline":"BA","ticket_count":1247,"file_key":"...","correlation_id":"...","query_duration_ms":2341}` |
| IAM role | Lambda execution role with `sns:Publish` |
| Failure path | SNS failure → Lambda error → Step Functions retry |
| correlation_id location | Message attribute |

### Hop 8: QuickSight → Athena

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (direct query mode) |
| Sync or Async | Sync |
| Payload shape | `SELECT airline_code, date, COUNT(*) FROM ticket_db.issues GROUP BY airline_code, date` |
| IAM role | QuickSight service role with `athena:StartQueryExecution`, `s3:GetObject` on landing bucket |
| Failure path | Query timeout → dashboard shows error; CloudWatch alarm |
| correlation_id location | Not applicable (aggregated analytics) |

## Risks
1. **Athena cold start:** First query after Glue Crawler update may take >5 min; pre-warm with scheduled dummy query.
2. **Step Functions cost:** High file volume (>100 airlines) means many concurrent executions; consider Express Workflows for cost optimization.

---

# Comparison

**Option A** is simpler (4 hops vs 8), meets 5-minute SLA reliably via Dynam
