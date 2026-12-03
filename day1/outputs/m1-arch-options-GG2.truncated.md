# M1 architecture options - GG2

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 366/1200_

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

## AWS Services Flow
1. S3 (landing bucket)
2. Lambda (parser)
3. DynamoDB (aggregation table)
4. DynamoDB Streams
5. Lambda (notifier)
6. SNS (finance notification)
7. QuickSight (dashboard)

## Service Boundary Analysis

### Hop 1: S3 → Lambda (parser)

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (S3 Event Notification) |
| **Sync or Async** | Async |
| **Payload Shape** | `{"Records":[{"s3":{"bucket":{"name":"settlement-landing"},"object":{"key":"ticket_issue_AA_20240115.csv"}}}]}` with correlation_id=`s3-request-id` |
| **IAM Role** | Lambda execution role with `s3:GetObject` on `settlement-landing/*` |
| **Failure Path** | Lambda DLQ → SQS; S3 object remains; CloudWatch alarm on DLQ depth |
| **Correlation ID** | Lives in Lambda context as `event.Records[0].responseElements['x-amz-request-id']`; logged to CloudWatch |

### Hop 2: Lambda (parser) → DynamoDB

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Lambda writes) |
| **Sync or Async** | Sync (BatchWriteItem) |
| **Payload Shape** | `{"airline_code":"AA","date":"2024-01-15","ticket_count":1247,"file_key":"ticket_issue_AA_20240115.csv","correlation_id":"abc-123"}` |
| **IAM Role** | Lambda execution role with `dynamodb:PutItem` on `settlement-aggregates` table |
| **Failure Path** | Lambda retries 2x with exponential backoff; unprocessed items → DLQ; original file remains in S3 |
| **Correlation ID** | Stored as DynamoDB attribute `correlation_id`; derived from S3 request ID |

### Hop 3: DynamoDB → Lambda (notifier) via Streams

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Stream triggers Lambda) |
| **Sync or Async** | Async (near real-time, <1s latency) |
| **Payload Shape** | `{"Records":[{"dynamodb":{"NewImage":{"airline_code":{"S":"AA"},"ticket_count":{"N":"1247"},"correlation_id":{"S":"abc-123"}}}}]}` |
| **IAM Role** | Lambda execution role with `dynamodb:GetRecords`, `dynamodb:GetShardIterator` on stream ARN |
| **Failure Path** | Lambda retries until success or 24h retention; failed batches → DLQ; bisect-on-error enabled |
| **Correlation ID** | Extracted from `NewImage.correlation_id`; passed to SNS message |

### Hop 4: Lambda (notifier) → SNS

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (Lambda publishes) |
| **Sync or Async** | Sync (publish call) |
| **Payload Shape** | `{"airline":"AA","ticket_count":1247,"date":"2024-01-15","file":"ticket_issue_AA_20240115.csv","timestamp":"2024-01-15T10:23:45Z"}` (no PNR/fare_amount) |
| **IAM Role** | Lambda execution role with `sns:Publish` on `settlement-finance-alerts` topic |
| **Failure Path** | Lambda retries 2x; SNS delivery retries per subscription; failed messages → DLQ |
| **Correlation ID** | Included as SNS MessageAttribute `correlation_id` |

### Hop 5: DynamoDB → QuickSight

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Pull (QuickSight queries on-demand) |
| **Sync or Async** | Sync (direct query) |
| **Payload Shape** | SPICE dataset refresh: `SELECT airline_code, date, ticket_count FROM settlement-aggregates WHERE date >= CURRENT_DATE - 30` |
| **IAM Role** | QuickSight service role with `dynamodb:DescribeTable`, `dynamodb:Scan` on `settlement-aggregates` |
| **Failure Path** | Query timeout (30s) → dashboard shows stale data; CloudWatch alarm on failed refreshes |
| **Correlation ID** | Not propagated; QuickSight logs query execution ID separately |

## Risks
1. **Dynam
