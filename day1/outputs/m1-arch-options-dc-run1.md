# Architecture options (2) - dc

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 549/1812_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, ~1-2 KB (12-25 ticket rows plus one header row in today's samples), columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** One file per airline per day, uploaded by agencies to the `raw/` zone of the S3 bucket at any time of day; today that is 3 files a day (AI, BA, EK), and the design should cope with more airlines without changes.

**Must:**
- Keep every uploaded file unchanged in `raw/` for audit (no overwrite, no edit in place).
- Make the ticket count per airline (`airline_code`, `row_count`) visible to finance within 5 minutes of upload.
- Trace every file end to end with one `correlation_id` on every log line (one JSON object per line).

**Must not:**
- No servers or containers to patch or keep running (no EC2, no ECS).
- Never log `fare_amount`, PNRs, ticket numbers or file contents - log only identifiers and counts.

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.


## Bedrock answer

# Option A: S3 → EventBridge → Lambda → DynamoDB → API Gateway

**Summary:** Event-driven pipeline with DynamoDB aggregation table and REST API for finance dashboard.

**Services in order:**
1. S3 (raw bucket)
2. EventBridge (default bus)
3. Lambda (FileProcessor)
4. DynamoDB (TicketCounts table)
5. API Gateway (REST)
6. Lambda (QueryAPI)

## Hop-by-hop analysis

### Hop 1: S3 → EventBridge

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Async | S3 event notification JSON (bucket, key, size) | S3 service role | Dead event after 24h retry | Generated from s3:requestId in EventBridge |

### Hop 2: EventBridge → Lambda (FileProcessor)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Async | EventBridge event envelope with S3 detail | EventBridge execution role | DLQ after 2 retries | Passed in event context |

### Hop 3: Lambda → S3 (read file)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Pull | Sync | GetObject request, CSV stream response | Lambda execution role (s3:GetObject) | Lambda retry then DLQ | Logged in Lambda context |

### Hop 4: Lambda → DynamoDB

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Sync | PutItem: airline_code (PK), date (SK), count, file_key | Lambda execution role (dynamodb:PutItem) | Lambda retry then DLQ | Stored as item attribute |

### Hop 5: API Gateway → Lambda (QueryAPI)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Sync | HTTP GET query params (airline, date range) | API Gateway execution role | 5xx error to caller | Generated from request-id header |

### Hop 6: Lambda → DynamoDB (query)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Pull | Sync | Query: GSI on date, filter airline | Lambda execution role (dynamodb:Query) | 5xx to API Gateway | Logged in Lambda context |

**Risks:**
1. **Concurrent uploads same airline/date:** Last write wins in DynamoDB; need conditional writes or append pattern.
2. **CSV parsing errors:** Malformed files fail Lambda; need S3 Select pre-validation or error bucket routing.

---

# Option B: S3 → Lambda → Kinesis Firehose → S3 (processed) + Athena

**Summary:** Stream aggregation with Firehose buffering and Athena for ad-hoc finance queries on processed data.

**Services in order:**
1. S3 (raw bucket)
2. Lambda (FileParser)
3. Kinesis Data Firehose
4. S3 (processed bucket, partitioned)
5. Athena (query engine)
6. QuickSight or Lambda (finance interface)

## Hop-by-hop analysis

### Hop 1: S3 → Lambda (direct trigger)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Async | S3 event JSON (bucket, key, size, etag) | S3 service role | Lambda DLQ after retries | Generated from S3 request-id |

### Hop 2: Lambda → S3 (read)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Pull | Sync | GetObject, stream CSV bytes | Lambda execution role (s3:GetObject) | Lambda timeout then DLQ | Logged in CloudWatch |

### Hop 3: Lambda → Kinesis Firehose

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Async | PutRecordBatch: JSON per airline (airline_code, date, count, file_key) | Lambda execution role (firehose:PutRecordBatch) | Firehose error bucket after retries | Embedded in JSON record |

### Hop 4: Firehose → S3 (processed)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Push | Async | Buffered JSONL files, partitioned by date | Firehose service role (s3:PutObject) | Error bucket for failed batches | Preserved in JSONL lines |

### Hop 5: Athena → S3 (scan)

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Pull | Sync | SQL query, Parquet/JSON scan, result set | Athena execution role (s3:GetObject, s3:ListBucket) | Query failure, partial results | Query execution ID |

### Hop 6: QuickSight/Lambda → Athena

| Push/Pull | Sync/Async | Payload | IAM Role | Failure Path | Correlation ID |
|-----------|------------|---------|----------|--------------|----------------|
| Pull | Sync | StartQueryExecution API, result location pointer | QuickSight/Lambda role (athena:StartQueryExecution) | Timeout or query error | Passed as client token |

**Risks:**
1. **Firehose 60s buffer delay:** May breach 5-minute SLA if file arrives just after buffer flush.
2. **Athena cold start:** First query after partition add takes 8-15 seconds; finance sees stale data.

---

# Comparison

| Dimension | Option A (EventBridge+DynamoDB) | Option B (Firehose+Athena) |
|-----------|--------------------------------|---------------------------|
| **Latency** | <10s end-to-end | 60-90s (Firehose buffer) |
| **Query flexibility** | Fixed API, pre-aggregated | SQL ad-hoc, raw detail |
| **Cost (3 files/day)** | $2-3/month (Lambda+DDB) | $8-12/month (Firehose+Athena queries) |
| **Audit trail** | DynamoDB point-in-time recovery | S3 versioning + Athena history |
| **Complexity** | 6 components, 2 Lambdas | 6 components, Glue crawler needed |
