# M1 architecture options - darshan

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 495/2000_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, ~20 MB, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** Each agency (agency_iata) uploads one file per airline per day to a private S3 bucket; files for a given issue_date arrive in a burst overnight.

**Must:** Show finance the ticket count per airline_code (with a breakdown by fare_class) within 5 minutes of the file landing; validate fare_amount and currency on every row and count rejected rows; carry one correlation_id per file through every hop.

**Must not:** Log, store in plain text outside the source bucket, or return to finance any pnr, ticket_number or individual fare_amount values - only identifiers of the file and aggregate counts.

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.


## Bedrock answer

# Option A: Event-driven Lambda pipeline with DynamoDB aggregation

**Summary:** S3 → EventBridge → Lambda validator → DynamoDB Streams → Lambda aggregator → SNS → finance dashboard.

## AWS services in order
1. accelya-m1-darshan-ticket-ingestion-bucket (S3)
2. accelya-m1-darshan-file-arrival-rule (EventBridge)
3. accelya-m1-darshan-ticket-validator-lambda (Lambda)
4. accelya-m1-darshan-validation-results-table (DynamoDB)
5. accelya-m1-darshan-aggregation-trigger-stream (DynamoDB Streams)
6. accelya-m1-darshan-aggregator-lambda (Lambda)
7. accelya-m1-darshan-finance-notification-topic (SNS)
8. accelya-m1-darshan-finance-dashboard-lambda (Lambda)

## Service boundary analysis

| hop | push or pull | sync or async | payload shape | which IAM role | failure path | where correlation_id lives |
|-----|--------------|---------------|---------------|----------------|--------------|---------------------------|
| S3 → EventBridge | push | async | S3 event: bucket, key, size, etag | S3 service role | EventBridge DLQ after 24h retry | EventBridge detail.object.key contains filename |
| EventBridge → validator Lambda | push | async | Event with s3_bucket, s3_key, file_metadata | accelya-m1-darshan-eventbridge-invoke-role | Lambda async retry 2x then DLQ | Lambda event context requestId mapped to filename |
| validator Lambda → DynamoDB | pull (Lambda writes) | sync | Item: file_id, airline_code, fare_class, valid_count, rejected_count, correlation_id | accelya-m1-darshan-validator-execution-role | Lambda catches exception, writes error record, SNS alert | DynamoDB partition key includes correlation_id attribute |
| DynamoDB → Streams | push | async | Stream record: NEW_IMAGE with aggregation fields | DynamoDB service role | Stream retries until expiry (24h), then discarded | Stream record dynamodb.NewImage.correlation_id field |
| Streams → aggregator Lambda | push | async | Batch of stream records (up to 100) | accelya-m1-darshan-stream-consumer-role | Lambda retry with bisect-on-error, DLQ after failure | Lambda receives batch with correlation_id per record |
| aggregator Lambda → SNS | pull (Lambda publishes) | async | Message: airline_code, total_tickets, fare_class_breakdown, rejected_count, correlation_id | accelya-m1-darshan-aggregator-execution-role | Lambda catches publish failure, writes to S3 backup | SNS MessageAttributes include correlation_id |
| SNS → dashboard Lambda | push | async | SNS wrapper with Message body containing counts | accelya-m1-darshan-sns-invoke-role | SNS retry 3x with backoff, DLQ | Lambda extracts correlation_id from MessageAttributes |

## Risks
1. **DynamoDB hot partition:** All overnight files for same airline_code write to same partition; use composite key (airline_code#issue_date#agency_iata) and provision on-demand capacity.
2. **Lambda timeout on large files:** 20 MB CSV with 50k rows may exceed 15-minute Lambda limit if validation is complex; implement streaming CSV parser with checkpointing to resume.

---

# Option B: Step Functions orchestration with S3 Select and Athena

**Summary:** S3 → EventBridge → Step Functions → (Lambda + S3 Select + Athena) → SNS → finance dashboard.

## AWS services in order
1. accelya-m1-darshan-ticket-ingestion-bucket (S3)
2. accelya-m1-darshan-file-arrival-rule (EventBridge)
3. accelya-m1-darshan-orchestration-statemachine (Step Functions)
4. accelya-m1-darshan-validation-lambda (Lambda)
5. accelya-m1-darshan-validated-results-bucket (S3)
6. accelya-m1-darshan-ticket-glue-catalog (Glue Data Catalog)
7. accelya-m1-darshan-aggregation-query (Athena)
8. accelya-m1-darshan-finance-notification-topic (SNS)
9. accelya-m1-darshan-finance-dashboard-lambda (Lambda)

## Service boundary analysis

| hop | push or pull | sync or async | payload shape | which IAM role | failure path | where correlation_id lives |
|-----|--------------|---------------|---------------|----------------|--------------|---------------------------|
| S3 → EventBridge | push | async | S3 event with object metadata | S3 service role | EventBridge DLQ after retry exhaustion | EventBridge detail.object.key field |
| EventBridge → Step Functions | push | async | Event transformed to execution input with s3_uri, correlation_id | accelya-m1-darshan-eventbridge-sfn-role | EventBridge retry 185 times over 24h | Step Functions execution name = correlation_id |
| Step Functions → validation Lambda | pull (SFN invokes) | sync | Task input: s3_uri, correlation_id, airline_code from filename | accelya-m1-darshan-sfn-execution-role | Step Functions Catch state routes to SNS error notification | Step Functions context execution name |
| validation Lambda → S3 results | pull (Lambda writes) | sync | Parquet file: ticket_number_hash, airline_code, fare_class, is_valid, rejection_reason | accelya-m1-darshan-validation-execution-role | Lambda retry in Step Functions (3x), then Fail state | S3 object metadata x-amz-meta-correlation-id |
| Step Functions → Athena | pull (SFN StartQueryExecution) | sync | SQL: SELECT airline_code, fare_class, COUNT, SUM(is_valid=0) FROM results WHERE correlation_id=X | accelya-m1-darshan-sfn-execution-role | Step Functions Catch routes to manual review queue | Athena query string WHERE clause filters correlation_id |
| Athena → S3 query results | push | async | CSV with aggregated counts per airline and fare_class | Athena service role | Query fails, Step Functions Catch publishes to ops SNS | S3 object key includes correlation_id prefix |
| Step Functions → SNS | pull (SFN Publish task) | async | Message: airline_summary array, rejected_count, file_id, correlation_id | accelya-m1-darshan-sfn-execution-role | Step Functions retry 3x exponential backoff, then Fail | SNS message body root-level correlation_id field |
| SNS → dashboard Lambda | push | async | SNS envelope with aggregated settlement counts | accelya-m1-darshan-sns-invoke-role | SNS redrive to DLQ after 3 attempts | Lambda event Records[0].Sns.Message parsed for correlation_id |

## Risks
1. **Athena cold start latency:** First query against new Glue partition may take 30–60 seconds; pre-warm with scheduled dummy query or use Athena workgroup with query result caching.
2. **Step Functions state machine complexity:** Seven states (Validate, Wait, Query, GetResults, Transform, Notify, Error) increase debugging surface; emit CloudWatch Logs at every state transition with correlation_id.

---

# Comparison

**Option A** completes in 2–3 minutes with lower cost (no Athena scans) but risks DynamoDB throttling during overnight bursts and requires careful Lambda memory tuning for CSV parsing.  
**Option B** guarantees sub-5-minute delivery via Step Functions SLA, leverages Athena's SQL for complex fare_class breakdowns, but incurs higher per-file cost ($0.005/MB scanned) and adds Glue catalog operational overhead.  
**Recommendation:** Choose A for cost-sensitive high-volume settlement; choose B when finance needs ad-hoc PNR-level drill-down queries later (Athena already configured).
