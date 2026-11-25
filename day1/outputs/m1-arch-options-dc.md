# Architecture options (2) - dc

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 549/1306_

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

**Summary:** Event-driven pipeline with EventBridge routing, Lambda aggregation, DynamoDB storage, and API Gateway for finance dashboard.

## AWS Services Flow
S3 (`raw/`) → EventBridge → Lambda (Parser) → DynamoDB → API Gateway → Finance UI

## Hop Analysis

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | correlation_id Location |
|-----|-----------|------------|---------------|----------|--------------|------------------------|
| S3 → EventBridge | Push | Async | S3 event notification (bucket, key, size) | S3 service role | Dead event, no retry | Generated from S3 requestId |
| EventBridge → Lambda | Push | Async | Event pattern match (prefix=raw/, suffix=.csv) | EventBridge execution role | DLQ after 2 retries | Event detail passthrough |
| Lambda → DynamoDB | Push | Sync | Item: {airline_code, date, count, correlation_id, timestamp} | Lambda execution role | Lambda retry, then DLQ | Lambda environment variable |
| DynamoDB → API Gateway | Pull | Sync | Query by airline_code, date range | API Gateway execution role | 5xx error to client | Query parameter or header |

## Lambda Parser Logic
- Parse S3 key for airline/date
- Count CSV rows minus header
- Write atomic item to DynamoDB table `TicketCounts` (partition: airline_code, sort: date)
- Log: `{"correlation_id":"xyz","airline":"AI","count":23,"file":"raw/ticket_issue_AI_20250115.csv"}`

## Risks
1. **EventBridge rule limit:** 300 rules per bus; scaling beyond 300 airlines requires rule consolidation or multiple buses.
2. **Lambda cold start:** First file per day may take 3-4 seconds; finance sees 4-minute SLA instead of 5-minute, tight margin.

---

# Option B: S3 → Lambda (Direct) → SNS → Lambda (Aggregator) → S3 (Results) + CloudWatch Dashboard

**Summary:** Direct S3-to-Lambda trigger, SNS fan-out for decoupling, results written to queryable S3 prefix with CloudWatch metrics.

## AWS Services Flow
S3 (`raw/`) → Lambda (Counter) → SNS Topic → Lambda (Writer) → S3 (`results/`) + CloudWatch

## Hop Analysis

| Hop | Push/Pull | Sync/Async | Payload Shape | IAM Role | Failure Path | correlation_id Location |
|-----|-----------|------------|---------------|----------|--------------|------------------------|
| S3 → Lambda | Push | Async | S3 PUT event (object key, etag) | S3 invocation role | Lambda retry 3x, then fail | X-Ray trace ID becomes correlation_id |
| Lambda → SNS | Push | Async | JSON: {airline_code, date, count, correlation_id, s3_key} | Lambda execution role | SNS DLQ after failure | Message attribute `CorrelationId` |
| SNS → Lambda | Push | Async | SNS message wrapper with JSON body | SNS service role | Lambda DLQ after 2 retries | SNS message attribute |
| Lambda → S3 | Push | Sync | JSON object: results/airline=AI/date=2025-01-15/summary.json | Lambda execution role | Lambda retry, log error | Object metadata `x-amz-meta-correlation-id` |
| Lambda → CloudWatch | Push | Async | PutMetricData: TicketCount dimension by airline_code | Lambda execution role | Best-effort, no DLQ | Log stream name suffix |

## Lambda Counter Logic
- Triggered per file upload
- Count rows: `len(csv_lines) - 1`
- Publish to SNS with correlation_id from X-Ray

## Lambda Writer Logic
- Consume SNS messages
- Write JSON summary to S3 partitioned path
- Emit CloudWatch custom metric `TicketsByAirline`

## Risks
1. **S3 eventual consistency:** Finance queries `results/` prefix; newly written objects may not appear in LIST for 1-2 seconds.
2. **SNS throttle:** 30,000 msg/sec limit shared; burst uploads (100 airlines simultaneously) could hit publish throttle, causing Lambda retries.

---

# Comparison

| Criterion | Option A (EventBridge+DynamoDB) | Option B (SNS+S3 Results) |
|-----------|--------------------------------|---------------------------|
| **Query latency** | <50ms (DynamoDB GetItem) | 200-500ms (S3 GET) |
| **Finance UX** | API Gateway REST endpoint | CloudWatch dashboard or S3 console |
| **Audit trail** | DynamoDB streams for history | S3 versioning on results bucket |
| **Cost (1000 files/day)** | $8/month (Lambda+DynamoDB+API GW) | $3/month (Lambda+SNS+S3) |
| **Scaling ceiling** | 40K WCU DynamoDB limit | Unlimited S3 PUT throughput |
| **Operational complexity** | API Gateway auth/throttling config | CloudWatch dashboard JSON template |

**Recommendation:** Option A for sub-minute finance queries; Option B if cost and S3-native audit matter more than query speed.
