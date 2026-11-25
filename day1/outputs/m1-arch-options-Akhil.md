# M1 architecture options - Akhil

_model: us.anthropic.claude-haiku-4-5-20251001-v1:0 | tokens in/out: 443/1200_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

Input: CSV file ticket_issue_<airline>_<date>.csv, approximately 25 MB per file, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

Arrival: Each agency uploads one CSV file daily. Assume 100 files per day across all agencies, with peak arrivals of up to 20 files within 5 minutes. Multiple agencies may upload simultaneously.

Must:
Original CSV files must be retained unchanged for audit purposes.
Finance must be able to view successfully processed and rejected row counts per airline.
Duplicate file uploads must be detected and must not result in duplicate ticket counts.

Must not:
No servers to provision, maintain or patch.
Never log or display fare_amount, ticket numbers or PNR lists.

Constraints: serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

Output wanted: two architecture options, answered against the six service-boundary questions for every hop.


## Bedrock answer

# Option 1: S3 → Lambda → DynamoDB → EventBridge → SNS

**Summary:** Synchronous file validation with asynchronous finance notifications via event-driven architecture.

**Service sequence:** S3 → Lambda (validation) → DynamoDB (state) → EventBridge (aggregation) → SNS (finance alert) → SQS (finance queue)

**Service boundaries:**

| Hop | Direction | Timing | Payload | IAM Role | Failure | Correlation ID |
|-----|-----------|--------|---------|----------|---------|-----------------|
| S3 → Lambda | Push | Sync | S3 event (bucket, key, size) | Lambda execution role (s3:GetObject) | Lambda DLQ via EventBridge | `s3-event-id` + `airline_code-date` |
| Lambda → DynamoDB | Push | Sync | `{airline_code, date, file_hash, row_count_success, row_count_reject, status, timestamp}` | Lambda execution role (dynamodb:PutItem, GetItem) | DynamoDB write throttle → Lambda retry (3x) then CloudWatch alarm | Embedded in item as `pk=airline_code#date` |
| DynamoDB → EventBridge | Pull | Async | Lambda polls DynamoDB every 60s; emits `{airline_code, date, totals}` | Lambda execution role (dynamodb:Query) | Missed window → manual finance query via CloudWatch dashboard | `airline_code-date` in event detail |
| EventBridge → SNS | Push | Async | `{airline_code, date, success_count, reject_count, file_count}` (no PNR/ticket/fare) | EventBridge service role (sns:Publish) | SNS delivery failure → EventBridge DLQ (SQS) | Passed through event metadata |
| SNS → Finance SQS | Push | Async | Same as SNS message | SNS service role (sqs:SendMessage) | Message expires after 4 days; finance polls SQS | Retained in SQS message attributes |

**Risks:**
1. **5-minute SLA miss:** Polling Lambda every 60s means aggregation window can slip to 120s; if 20 files arrive in first 30s, finance sees results at 90–150s. Mitigation: reduce poll interval to 30s or use DynamoDB Streams.
2. **Duplicate detection race condition:** Two identical files uploaded simultaneously may both pass hash check before either writes to DynamoDB. Mitigation: use conditional writes (DynamoDB `ConditionExpression` on file_hash as GSI).

---

# Option 2: S3 → SQS → Lambda (batch) → RDS Aurora → CloudWatch Logs Insights

**Summary:** Batch-oriented processing with relational deduplication and SQL-based finance reporting.

**Service sequence:** S3 → SQS → Lambda (batch consumer) → Aurora PostgreSQL (settlement DB) → CloudWatch Logs Insights (finance dashboard)

**Service boundaries:**

| Hop | Direction | Timing | Payload | IAM Role | Failure | Correlation ID |
|-----|-----------|--------|---------|----------|---------|-----------------|
| S3 → SQS | Push | Async | `{bucket, key, airline_code, date, file_size}` via S3 event notification | S3 service role (sqs:SendMessage) | SQS DLQ after 3 visibility timeouts | `airline_code-date-upload-timestamp` |
| SQS → Lambda | Pull | Async | Batch of up to 10 messages; Lambda processes sequentially | Lambda execution role (sqs:ReceiveMessage, DeleteMessage) | Partial batch failure → failed messages return to queue; CloudWatch alarm on DLQ depth | Extracted from SQS message body |
| Lambda → Aurora | Push | Sync | `INSERT INTO ticket_batches (airline_code, date, file_hash, row_success, row_reject, processed_at) VALUES (...)` with `ON CONFLICT (file_hash) DO NOTHING` | Lambda execution role (rds-db:connect + rds:DescribeDBInstances) | Aurora connection pool exhaustion → Lambda backoff + exponential retry; write to CloudWatch Logs | Passed as SQL comment or stored procedure parameter |
| Aurora → CloudWatch Logs | Push | Async | Lambda emits structured JSON: `{airline_code, date, success_count, reject_count, file_count, timestamp}` | Lambda execution role (logs:CreateLogStream, PutLogEvents) | Log group quota → alarm triggers; finance queries via Logs Insights | Embedded in JSON as `correlation_id` field |
| CloudWatch Logs → Finance | Pull | Async | Finance runs Logs Insights query: `fields airline_code, date, success_count, reject_count | stats sum(success_count) by airline_code` | IAM user/role (logs:StartQuery, GetQueryResults) | Query timeout after 15 min; results cached in S3 for audit | Visible in query results as `correlation
