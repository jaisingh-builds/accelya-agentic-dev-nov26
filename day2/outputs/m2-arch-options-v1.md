# M2 - Cancellation refund decision: production design (v1)

Builds on `m2-arch-options.md` (Option A was chosen). This version adds:
- a reporting path that does not scan DynamoDB
- alerting on the DLQ and on failures
- security and operations
- a cost for the whole solution
- a guide to the services that came up in class: Athena, Firehose, Kinesis, Glue, CloudWatch alarms, Aurora Serverless, EventBridge

Region us-east-1. Load: 4,000 cancellations/day (**120,000/month**), peaks of 50/min. Ordering per `pnr`. Synthetic data only.

---

## 1. End-to-end architecture

```
                 +--------------------------------------------------------------+
 Producer  --->  | SQS FIFO  accelya-m2-<L>-cancellations.fifo                  |
 (SendMessage,   |  MessageGroupId = pnr, DedupId = event_id, SSE-SQS           |
  correlation_id)|  redrive: maxReceiveCount 3 -> DLQ ...-cancellations-dlq.fifo|
                 +------------------------------+-------------------------------+
                                                | event source mapping (pull, batch 10,
                                                | ReportBatchItemFailures, max concurrency 10)
                                                v
                 +--------------------------------------------------------------+
                 | Lambda accelya-m2-<L>-refund-decision  (Python 3.12, 256 MB) |
                 |  rules -> decision; JSON logs; correlation_id + message_id   |
                 +------------------------------+-------------------------------+
                                                | PutItem (conditional on event_id)
                                                v
                 +--------------------------------------------------------------+
                 | DynamoDB accelya-m2-<L>-refund-decisions  (on-demand, PITR,  |
                 |  deletion protection). PK event_id; GSI settlement_date      |
                 |  -> ONLINE lookups: "what was decided for this ticket?"      |
                 +------------------------------+-------------------------------+
                                                | DynamoDB Streams (NEW_IMAGE)
                                                v
                 EventBridge Pipe accelya-m2-<L>-decisions-pipe (filter: INSERT)
                                                |
                                                v
                 Firehose accelya-m2-<L>-decisions  (buffer 5 min, JSON -> Parquet
                                                |    using the Glue table schema)
                                                v
                 S3 accelya-m2-<L>-decisions-lake/decisions/settlement_date=YYYY-MM-DD/
                                                |
                 Glue Data Catalog table (partition projection, NO crawler)
                                                |
                                                v
                 Athena workgroup accelya-m2-<L>-settlement (10 GB per-query scan limit)
                   ^                             -> REPORTS: daily settlement totals, audits
                   |
                 EventBridge Scheduler  cron(0 1 * * ? *)  -> Athena StartQueryExecution
                                                -> CSV in s3://...-reports/daily/

 ALERTING
   CloudWatch alarms -----> SNS topic accelya-m2-<L>-alerts -----> email / Chatbot (Teams/Slack)
     DLQ ApproximateNumberOfMessagesVisible > 0           (a record failed 3 times)
     Queue ApproximateAgeOfOldestMessage > 900 s          (decisions are falling behind)
     Lambda Errors > 0 / Throttles > 0 (5 min)
     Log metric filter level=ERROR count > 10 (5 min)     (bad bodies building up)
     Firehose DeliveryToS3.Success < 1 (15 min)           (the reporting lake has stalled)
     Pipe ExecutionFailed > 0
```

### Why reporting is separated from DynamoDB

DynamoDB serves **online** lookups by key, such as "what was decided for event evt-1002". The settlement team's **reports** (totals per day, per airline, per rule, audits over months) need SQL over many rows. There are three ways to get that SQL:

| Approach | How | Problem |
|---|---|---|
| Athena DynamoDB connector, or a `Scan` from a script | A query runs a full table **Scan** | Cost grows with table size × number of queries. It uses table capacity and can throttle the live decision writes. At 1.4 GB (year 2) and 100 report queries/day, it is ~180k read units per query, **~$70/month**, and growing. |
| DynamoDB export to S3 (full or incremental) | Scheduled export, then Athena | Good for nightly batches. Full export costs $0.10/GB each run. Data is hours old. Exports need PITR. |
| **Streams -> Pipe -> Firehose -> S3 Parquet -> Athena (chosen)** | Each new decision is copied once, as it happens | No scans. About 5 minutes behind. Athena reads only one day's partition (~1 MB of Parquet). Cost stays flat as history grows. |

**Firehose vs the non-goal "No Kinesis":**
- Amazon Data Firehose (formerly *Kinesis* Data Firehose) is a fully managed delivery service, with no shards or servers.
- The non-goal was aimed at Kinesis Data Streams and MSK, which you size and pay for by the hour.
- Confirm with the course lead that Firehose is allowed. If it isn't, use the "DynamoDB incremental export" row above.

---

## 2. Service boundaries for the new hops

(The hops Producer -> SQS, SQS -> Lambda and Lambda -> DynamoDB are in `m2-arch-options.md`, Option A.)

```
Hop: DynamoDB Streams -> EventBridge Pipe
1 Push/pull : Pull. The Pipe polls the stream shard.
2 Sync/async: Async. The decision Lambda never waits for reporting.
3 Payload   : Stream record, NEW_IMAGE, DynamoDB JSON (AWS versions it). Pipe filter: eventName = INSERT.
4 Role      : Pipe role: dynamodb:DescribeStream, GetRecords, GetShardIterator, ListStreams on the stream ARN.
5 Failure   : Retry 3, then on-failure DLQ SQS accelya-m2-<L>-pipe-dlq. Stream records expire after 24 h,
              so the Pipe alarm must be acted on within a day.
6 Corr. ID  : correlation_id attribute in NEW_IMAGE.

Hop: EventBridge Pipe -> Firehose
1 Push/pull : Push. The Pipe calls firehose:PutRecordBatch.
2 Sync/async: Sync for the Pipe, async for the business flow.
3 Payload   : Flat JSON from the Pipe's input transformer: event_id, pnr, ticket_number, airline_code, fare_class,
              decision, refund_rule_id, refund_amount, currency, settlement_date, decided_at, correlation_id.
              NO passenger_name / contact_email (they never reach DynamoDB in the first place).
              Schema v1. Columns may be added, never renamed or removed (Parquet + Glue compatible).
4 Role      : Pipe role: firehose:PutRecordBatch on the delivery stream ARN.
5 Failure   : The Pipe retries, then sends to its DLQ. Firehose retries delivery to S3 for 24 h; records that fail Parquet
              conversion go to the errors/ prefix.
6 Corr. ID  : correlation_id column in every row.

Hop: Firehose -> S3 (lake)
1 Push/pull : Push.   2 Sync/async: Async; buffered 5 min or 64 MB.
3 Payload   : Parquet (Snappy). Prefix decisions/settlement_date=!{timestamp:yyyy-MM-dd}/
4 Role      : Firehose role: s3:PutObject, s3:AbortMultipartUpload on arn:...:accelya-m2-<L>-decisions-lake/decisions/*
              and errors/*; glue:GetTableVersions on the catalog table ARN.
5 Failure   : 24 h retry, then errors/ prefix. Alarm on DeliveryToS3.Success.
6 Corr. ID  : Column in the data. The S3 object key carries no correlation id.

Hop: EventBridge Scheduler -> Athena
1 Push/pull : Push. A universal target calls athena:StartQueryExecution (no Lambda).
2 Sync/async: Async. The query runs, and results land in S3.
3 Payload   : The SQL for yesterday's settlement_date, workgroup accelya-m2-<L>-settlement.
4 Role      : Scheduler role: athena:StartQueryExecution on the workgroup ARN, glue:GetTable/GetPartitions on the
              catalog ARNs, s3:GetObject on the lake, s3:PutObject on the reports bucket.
5 Failure   : Scheduler retries 3 times (DLQ accelya-m2-<L>-scheduler-dlq). A failed query raises an Athena alarm.
6 Corr. ID  : Report run id = the schedule's execution time. Rows keep their own correlation_id.

Hop: CloudWatch alarm -> SNS -> people
1 Push/pull : Push.   2 Sync/async: Async.
3 Payload   : Alarm state-change JSON (AWS-owned): alarm name, metric, threshold, state reason.
4 Role      : The SNS topic policy allows cloudwatch.amazonaws.com sns:Publish, scoped by aws:SourceArn to the alarm ARNs.
5 Failure   : SNS retries email/HTTPS delivery. If nobody is subscribed, the alarm still shows in the console (check the subscription is confirmed).
6 Corr. ID  : Not in the alarm. The runbook says to find the failed messageId in the DLQ, then search the logs by
              message_id or correlation_id.
```

---

## 3. Production readiness checklist

| Area | What we do | Why |
|---|---|---|
| Idempotency | SQS FIFO dedup on `event_id`; DynamoDB `attribute_not_exists(event_id)` | Redelivery never creates a second refund |
| Ordering | `MessageGroupId = pnr`; on failure, return the failed record and every later record in its group | A rebooking cannot overtake its cancellation |
| Back-pressure | ESM maximum concurrency 10; Lambda timeout 30 s; visibility timeout 180 s (6 × timeout) | A disruption peak cannot flood DynamoDB or downstream systems |
| Poison records | `maxReceiveCount = 3` -> FIFO DLQ; alarm at >0; **redrive runbook** (`StartMessageMoveTask` after the fix) | One bad record is held and visible, never lost |
| PII | Only the Lambda sees `passenger_name` / `contact_email`. They are not stored, not logged, and not in the lake | Least exposure; the lake is safe for analysts |
| Money | `Decimal`, ROUND_HALF_UP, stored as a string | No float rounding errors in refunds |
| Encryption | SSE-SQS, DynamoDB AWS-owned key, S3 SSE-S3 | No KMS key cost. Switch to a customer-managed key only if audit requires it ($1 per key per month + request charges) |
| IAM | One role per hop, named actions, ARN-scoped, never `*` | AGENTS.md rule; a compromised Lambda can only touch its own table |
| Data protection | DynamoDB PITR (35 days) + deletion protection; S3 versioning on the lake; Athena results expire after 30 days | Recover from a bad deploy; old query results don't pile up |
| Observability | JSON logs (`level, service, correlation_id, message_id, message`), 30-day retention in prod; metric filter on `level=ERROR` | Any decision can be traced from report row -> DynamoDB item -> log line |
| Alerting | 6 alarms -> SNS -> on-call email / Chatbot | Failures reach a person, not just a dashboard |
| Deployment | SAM; Lambda alias + CodeDeploy `Canary10Percent5Minutes`, rolled back automatically if the Errors alarm fires | A bad rule change reaches 10% of traffic, not 100% |
| Testing | `run_and_check.py` in CI; a rule table test for every `refund_rules.json` change | Rules are business logic and must be regression-tested |
| Rule changes | `refund_rules.json` is versioned; every decision stores `rules_version` | Auditors can see which rule version produced each refund |

---

## 4. Cost of the whole solution (120,000 events/month)

List prices from memory (us-east-1, free tier ignored). **Check them in the AWS Pricing Calculator before you share them.**

| Component | Usage | Monthly |
|---|---|---|
| Lambda (decision) | 120k req, 6,000 GB-s | $0.12 |
| SQS FIFO + DLQs | ~1M requests (incl. ~650k empty long polls) | $0.50 |
| DynamoDB writes | 240k WRU (item + GSI) | $0.15 |
| DynamoDB storage + PITR | ~60 MB, grows ~60 MB/month | $0.03 |
| DynamoDB Streams read by the Pipe | ~2.6M stream read requests (≈1 poll/s) | $0.52 |
| EventBridge Pipe | 120k events after the filter | $0.05 |
| Firehose ingest + Parquet conversion | 120k records × 5 KB rounding = 0.6 GB | $0.03 |
| S3 lake + reports (PUTs + storage) | ~9k PUTs, ~20 MB Parquet/month | $0.05 |
| Glue Data Catalog | 1 table, partition projection, no crawler | $0.00 (within the free 1M objects/requests) |
| Athena | 3,000 queries × 10 MB minimum = 30 GB scanned | $0.15 |
| EventBridge Scheduler | 30 runs | $0.00 (14M free per month) |
| CloudWatch alarms | 6 standard alarms × $0.10 | $0.60 |
| CloudWatch log metric filter | 1 custom metric | $0.30 |
| CloudWatch Logs | ~160 MB ingested | $0.08 |
| SNS | a few alerts, email | $0.00 |
| **Total** | | **≈ $2.60 / month** |

**What drives the cost:**
- **Monitoring and polling, not traffic.** Alarms, the metric, SQS empty polls and Stream polls are ~75% of the bill, and they cost the same at 10 events or 10 million.
- **At 10x volume (40k/day)** the total is about **$5–6/month**.
- **Cheaper option:** replace the Pipe with a tiny Lambda consumer on the stream. Lambda reads DynamoDB Streams for free, so this saves ~$0.50/month, but it uses one more of the course's 10 Lambda functions.

---

## 5. Service guide: use cases, cost, and when to prefer each

Prices: us-east-1 list prices from memory, free tier ignored. "Our estimate" = this platform at 120k events/month.

### 5.1 Amazon Athena
- **What:** serverless SQL (Trino/Presto) over files in S3. You pay per data scanned.
- **Use cases here:**
  - Daily settlement report (refunds per airline, per rule, per day)
  - Auditor questions ("all R-NOSHOW refunds for BA in November")
  - Reconciliation against BSP/ARC billing files that sit in S3
  - Ad-hoc analysis of AFV or Day 1 ingest files
- **Pricing:** $5 per TB scanned, 10 MB minimum per query. DDL and failed queries are free. Results are stored in S3 (normal S3 price).
- **Our estimate:** one day's partition is ~1 MB of Parquet, so each query is billed at 10 MB. 100 queries/day = **~$0.15/month**. The same report run as a DynamoDB scan via the connector costs **~$70/month by year 2** and keeps growing.
- **Preferred because:** no servers or clusters, and no idle cost. Parquet + partitions mean scans read megabytes, not the whole history. Analysts already know SQL.
- **Not for:** the live decision path (each query takes seconds); high-frequency dashboards that re-run the same query every minute (cache or use QuickSight SPICE instead).
- **Cost controls:** workgroup per-query scan limit, Parquet + Snappy, partition projection, `SELECT` only the needed columns, query results expire after 30 days.

### 5.2 Amazon Data Firehose
- **What:** fully managed delivery of streaming records to S3, Redshift, OpenSearch or HTTP. It buffers, batches, converts the format and retries for you.
- **Use cases here:**
  - Stream decisions into the S3 lake as Parquet
  - Ship CloudWatch Logs (via a subscription filter) to S3 for long-term, cheap audit retention
  - Feed a SIEM or HTTP endpoint
- **Pricing:**
  - Ingest: $0.029 per GB, with **each record rounded up to 5 KB**
  - Format conversion (JSON -> Parquet/ORC): $0.018 per GB
  - Dynamic partitioning: $0.02 per GB + $0.005 per 1,000 objects
  - No hourly cost
- **Our estimate:** 120k records × 5 KB = 0.6 GB -> **~$0.03/month**.
- **Preferred over:**
  - A Lambda that writes to S3, because Firehose batches into a few large files (Athena likes big files), converts to Parquet, retries for 24 h, and needs no code.
  - Kinesis Data Streams, because there are no shards to size and no hourly fee.
- **Not for:** sub-second delivery (minimum buffer ~60 s), or several independent consumers reading the same stream (use Kinesis Data Streams or EventBridge).
- **Watch:** the 5 KB rounding makes millions of tiny records expensive. Batch them with `PutRecordBatch`.

### 5.3 Amazon Kinesis Data Streams
- **What:** a durable, ordered (per partition key), replayable stream with many consumers, retention from 24 h up to 365 days, and sub-second latency.
- **Use cases where it fits:**
  - Very high-volume event feeds: GDS/NDC shopping logs, real-time fare-filing events at thousands per second
  - Several teams consuming the same feed independently
  - Replaying history to rebuild a downstream store
  - "Kinesis Data Streams for DynamoDB" when you need more than 24 h of change history or more than 2 stream consumers
- **Pricing:**
  - On-demand: $0.04 per stream-hour (**~$29/month even when idle**) + $0.08 per GB written + $0.04 per GB read
  - Provisioned: $0.015 per shard-hour (**~$11/month per shard**) + $0.014 per 1M PUT units
  - Extended retention and enhanced fan-out cost extra
- **Our estimate:** at least **$11–29/month** for traffic that SQS FIFO handles for ~$0.50.
- **Why we do not use it:**
  - Excluded by the non-goal.
  - Overkill at 50 msg/min.
  - A poison record blocks a whole shard (same weakness as Option C).
  - You manage shard scaling and the checkpoint position.
- **Prefer it when:** ingest goes above a few MB/s, more than ~2 consumers need the same ordered feed, or you need replay longer than SQS's 14 days.

### 5.4 AWS Glue
- **What:** three separate things:
  1. the **Data Catalog** (the table schemas Athena and Firehose use)
  2. **Crawlers** (infer schemas by reading files)
  3. **ETL jobs** (serverless Spark/Python)
- **Use cases here:**
  - The Catalog table `accelya_m2_<L>.refund_decisions` is the schema Firehose uses for Parquet conversion and Athena queries.
  - An optional nightly ETL job compacts small Parquet files or joins decisions with BSP billing data.
- **Pricing:**
  - Catalog: first 1M objects and 1M requests per month free, then $1 per 100k objects and $1 per 1M requests
  - Crawler: $0.44 per DPU-hour, 10-min minimum ≈ **$0.07 per run**
  - ETL: $0.44 per DPU-hour, 1-min minimum, at least 2 DPU
- **Our estimate:** Catalog **$0**. A daily crawler would cost ~$2.20/month, so we avoid it with **partition projection**: Athena computes `settlement_date` partitions from a rule, with no crawler and no `MSCK REPAIR`. An optional nightly compaction job (2 DPU × 10 min) is ~$4.40/month.
- **Preferred because:** it is the shared schema for Athena, Firehose, Redshift Spectrum and EMR. Partition projection makes it free and always current.
- **Avoid:** scheduled crawlers on a fixed schema (you pay to re-learn a schema you already own); Glue ETL for small transforms a Lambda or Athena CTAS can do.

### 5.5 Amazon CloudWatch alarms (+ SNS)
- **What:** watches a metric (or several, with a composite alarm) and changes state when a threshold is crossed. Actions: SNS, Auto Scaling, EC2 actions, or a Lambda alias rollback via CodeDeploy.
- **Use cases here:**
  - **DLQ depth > 0** (a refund could not be decided, so a passenger is waiting)
  - **Age of oldest message > 15 min** (falling behind during a disruption)
  - Lambda Errors/Throttles
  - ERROR log count
  - Firehose delivery stalled
  - Pipe failures
  - Canary rollback during deploys
- **SNS:** the fan-out from alarm to people and tools: email, Teams/Slack via Chatbot, PagerDuty/Opsgenie (HTTPS), or a ticketing Lambda that opens a Jira issue.
- **Pricing:**
  - Alarms: $0.10 per standard alarm metric/month; $0.30 high-resolution; $0.50 composite; anomaly detection ≈ $0.30
  - Custom metric from a log metric filter: $0.30/month
  - SNS: first 1M publishes free, then $0.50 per 1M; email: first 1,000 free, then $2 per 100k
- **Our estimate:** 6 alarms + 1 metric ≈ **$0.90/month**. SNS ≈ $0.
- **Preferred over:**
  - Polling the DLQ from a Lambda on a schedule, because alarms are code-free, cheap, can't silently stop like a broken poller, and are what operations already watch.
  - EventBridge rules on SQS, because SQS emits no "message arrived in DLQ" event, so a metric alarm is the native signal.
- **Watch:** SQS metrics are reported every 5 minutes, so a DLQ alarm fires within ~5–10 minutes. Use `TreatMissingData = notBreaching`. Confirm the SNS email subscription, otherwise nobody is notified.

### 5.6 Amazon Aurora Serverless v2
- **What:** Aurora (PostgreSQL/MySQL) that scales capacity in 0.5 ACU steps (1 ACU ≈ 2 GB RAM). It can pause to 0 ACU when idle, with a resume of ~15 s.
- **Use cases where it fits:**
  - The **settlement ledger**, where refunds must join, in one transaction, with tickets, agencies, BSP periods and payments
  - Relational reporting with foreign keys
  - Reconciliation queries across many tables
  - Teams whose tools need PostgreSQL
- **Pricing:**
  - $0.12 per ACU-hour
  - Minimum 0.5 ACU running 24×7 ≈ **$44/month** (less with auto-pause, but each first query waits ~15 s to resume)
  - Storage $0.10 per GB-month; I/O $0.20 per 1M (or the I/O-Optimized tier)
  - Data API $0.35 per 1M requests
  - The Lambda needs VPC access plus RDS Proxy or the Data API
- **Our estimate:** **~$45–50/month**, against ~$0.20 for DynamoDB for the same writes.
- **Why we do not use it here:**
  - The decision is a single-key write with no joins.
  - It adds a VPC, connection management and a minimum hourly cost.
  - DynamoDB + Athena already covers lookups and reports.
- **Prefer it when:** decisions must be committed in the same transaction as ledger entries, or the reports need complex joins against relational settlement data that already lives in Aurora.

### 5.7 Amazon EventBridge (bus, Pipes, Scheduler)
- **What:** three related services:
  - **Event bus:** content-based routing of events to up to 5 targets per rule; archive and replay
  - **Pipes:** point-to-point source -> optional filter/enrich -> target, with no code
  - **Scheduler:** cron or one-off schedules that call 270+ AWS APIs directly
- **Use cases here:**
  - **Pipe:** DynamoDB Streams -> Firehose (the reporting path, no Lambda)
  - **Scheduler:** nightly Athena settlement report, and the replacement for cron on EC2
  - **Bus (future, Option B):** publish `refund.decided` so the payments, notifications and fraud teams can subscribe without changing the decision Lambda
- **Pricing:**
  - Custom bus events: $1 per 1M (64 KB chunks); delivery to AWS targets is free; archive $0.10 per GB + storage
  - Pipes: $0.40 per 1M requests after the filter (plus the source's own read cost)
  - Scheduler: 14M invocations/month free, then $1 per 1M
- **Our estimate:** Pipe ~$0.05 (+ ~$0.52 for stream reads), Scheduler $0, bus not used yet (would be ~$0.24 if added).
- **Preferred over:**
  - Glue code in Lambda, because Pipes and Scheduler remove whole Lambda functions (the course allows only 10)
  - SNS for routing, because the bus filters on any field in the payload, keeps archives and replays events
  - Kinesis for fan-out at this volume, because there is no hourly cost
- **Not for:** strict ordering (the bus is not FIFO, so put SQS FIFO behind it as in Option B); payloads above 256 KB; very high fan-out at millions of events per second.

### 5.8 Quick chooser

| Need | Use | Not |
|---|---|---|
| Ordered work queue per pnr | SQS FIFO | Kinesis (hourly cost, shard-level blocking) |
| Online lookup by key | DynamoDB | Aurora (minimum hourly cost, VPC) |
| Reports / SQL over history | S3 Parquet + Athena | DynamoDB Scan / Athena DynamoDB connector |
| Get data into S3 continuously | Firehose (via Pipe) | A custom Lambda that writes small files |
| Table schema for S3 data | Glue Catalog + partition projection | Scheduled crawlers |
| Nightly job | EventBridge Scheduler -> API | Cron on EC2, or a Lambda that only calls one API |
| Fan-out to other teams | EventBridge bus | Point-to-point SQS per team |
| Something failed -> tell a person | CloudWatch alarm -> SNS | A Lambda that polls the DLQ |
| Relational ledger with transactions | Aurora Serverless v2 | DynamoDB with hand-built joins |
| Very high-throughput replayable stream | Kinesis Data Streams | SQS (no replay, no multi-consumer) |

---

## 6. Open decisions for the reviewer
1. **Firehose and the "No Kinesis" non-goal:** confirm Firehose is allowed. If not, use a nightly DynamoDB incremental export to S3.
2. **Decision values:** the prompt lists `PENDING_REVIEW`, but the handler spec and `refund_rules.json` only have APPROVE / REJECT / MANUAL_REVIEW. Pick one set before building.
3. **Queue type:** the Lab 3 handler spec says a STANDARD queue. Per-pnr ordering needs FIFO, so the handler must stop at the first failure and return that messageId and every later one.
4. **Who receives the alerts:** the on-call email or Teams channel for the SNS subscription.
5. **Lambda budget:** this design uses 1 Lambda function out of the course's 10. The Pipe and Scheduler avoid 2 more.
