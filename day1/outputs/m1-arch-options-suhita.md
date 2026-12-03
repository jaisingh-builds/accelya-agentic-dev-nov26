# Architecture options (2) - suhita

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 404/1200_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_QF_<date>.csv` (airline_code QF), ~10 MB per file, about 10 ticket rows per file plus a header. Columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** 2 files per day, uploaded to S3 under `raw/`.

**Must:**
- Row count (tickets) per airline_code visible to finance within 5 minutes of upload.
- Every uploaded file kept unchanged in `raw/` for audit.

**Must not:**
- Never log fare_amount.
- No servers to patch.

**Constraints:** serverless only.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.


## Bedrock answer

# Option 1: S3 → EventBridge → Lambda → DynamoDB → QuickSight

**Summary:** Event-driven pipeline with Lambda parsing CSV and writing aggregates to DynamoDB for QuickSight dashboards.

**Services in order:**
1. S3 (`raw/` bucket)
2. EventBridge (S3 event notification)
3. Lambda (parser function)
4. DynamoDB (aggregation table)
5. QuickSight (finance dashboard)

## Hop 1: S3 → EventBridge

| Question | Answer |
|----------|--------|
| Push or Pull | Push (S3 emits event) |
| Sync or Async | Async |
| Payload shape | `{"bucket":"settlement-raw","key":"raw/ticket_issue_QF_20240115.csv","size":10485760,"eventTime":"2024-01-15T08:30:00Z"}` |
| IAM role | S3 service role with `events:PutEvents` to EventBridge |
| Failure path | S3 retries event delivery; dead-letter to EventBridge DLQ after 24h |
| correlation_id | `s3_object_key` becomes correlation_id |

## Hop 2: EventBridge → Lambda

| Question | Answer |
|----------|--------|
| Push or Pull | Push (EventBridge invokes) |
| Sync or Async | Async |
| Payload shape | EventBridge wraps S3 event: `{"detail":{"bucket":"...","key":"..."},"detail-type":"Object Created","correlation_id":"raw/ticket_issue_QF_20240115.csv"}` |
| IAM role | EventBridge execution role with `lambda:InvokeFunction` |
| Failure path | EventBridge retries 2x with exponential backoff; sends to EventBridge DLQ |
| correlation_id | Passed in `detail.correlation_id` field |

## Hop 3: Lambda → DynamoDB

| Question | Answer |
|----------|--------|
| Push or Pull | Push (Lambda writes) |
| Sync or Async | Sync (Lambda awaits PutItem response) |
| Payload shape | `{"pk":"FILE#raw/ticket_issue_QF_20240115.csv","sk":"AIRLINE#QF","ticket_count":10,"upload_timestamp":"2024-01-15T08:30:05Z","correlation_id":"raw/ticket_issue_QF_20240115.csv"}` (no fare_amount) |
| IAM role | Lambda execution role with `dynamodb:PutItem` on `settlement-aggregates` table |
| Failure path | DynamoDB throttle → Lambda retries with exponential backoff; Lambda timeout (5 min) → EventBridge DLQ |
| correlation_id | Written as attribute in DynamoDB item |

## Hop 4: DynamoDB → QuickSight

| Question | Answer |
|----------|--------|
| Push or Pull | Pull (QuickSight queries on refresh) |
| Sync or Async | Sync (SPICE refresh is synchronous query) |
| Payload shape | QuickSight issues `Scan` with filter: returns array of items `[{"airline_code":"QF","ticket_count":10,"upload_timestamp":"..."}]` |
| IAM role | QuickSight service role with `dynamodb:Scan`, `dynamodb:Query` |
| Failure path | Query timeout (30s) → QuickSight shows stale data; manual refresh required |
| correlation_id | Not propagated; QuickSight groups by `upload_timestamp` for finance view |

**Risks:**
1. **Lambda cold start + CSV parsing** may exceed 5-minute SLA if file is larger than expected or concurrent uploads occur.
2. **DynamoDB throttling** during high-concurrency uploads (multiple airlines) could delay writes and breach SLA.

---

# Option 2: S3 → Lambda (S3 trigger) → Timestream → Grafana

**Summary:** Direct S3-to-Lambda trigger writes time-series ticket counts to Timestream for real-time Grafana dashboards.

**Services in order:**
1. S3 (`raw/` bucket)
2. Lambda (S3 event source mapping)
3. Timestream (time-series database)
4. Grafana (managed service on AWS)

## Hop 1: S3 → Lambda

| Question | Answer |
|----------|--------|
| Push or Pull | Push (S3 invokes Lambda directly) |
| Sync or Async | Async |
| Payload shape | `{"Records":[{"s3":{"bucket":{"name":"settlement-raw"},"object":{"key":"raw/ticket_issue_QF_20240115.csv","size":10485760}}}],"correlation_id":"raw/ticket_issue_QF_20240115.csv"}` |
| IAM role | S3 service principal invokes Lambda; Lambda execution
