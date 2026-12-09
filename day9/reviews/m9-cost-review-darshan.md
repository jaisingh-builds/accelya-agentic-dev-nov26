# Lab 4 · Cost checklist

Learner: `darshan`  ·  Evidence: `python3 day9/scripts/cost_check.py` output, pasted below the table

For every WATCH line and at least three CHECK lines: the decision, and the fact it rests on (a price from the AWS
pricing page with its date, a measured value from your logs or metrics). Prices change: write where you read them.

Prices read on **2026-12-09** (us-east-1 / US East examples on the pages):
- CloudWatch, <https://aws.amazon.com/cloudwatch/pricing/>: logs ingestion **$0.50 per GB** (first 10 TB), log
  archival **$0.03 per GB-month**, custom metrics **$0.30 per metric-month** (first 10,000), standard alarms
  **$0.10 per alarm metric-month**; free tier 5 GB logs, 10 custom metrics, 10 alarm metrics, 3 dashboards.
- Lambda, <https://aws.amazon.com/lambda/pricing/>: free tier **1 million requests and 400,000 GB-seconds per month**.
  The per-ms duration table did not render in the page text, so I don't quote it.
- S3 (<https://aws.amazon.com/s3/pricing/>) and SageMaker Serverless Inference: the price tables did not render in
  the page text I could read, so **no price is quoted for them** below.

Measured in my estate today: decider **~2.0 KB of log per cancellation** (50 lines, 15,944 bytes for 8 decisions,
START/END/REPORT included); `insights.py lambda_health 90`: processor max **95 MB** used of 256 MB, max 625 ms;
decider max **107 MB** of 512 MB, p95 **2,375 ms** (includes one cold model call).

| # | Area | Setting today | Decision (keep / change to ...) | Fact it rests on |
|---|---|---|---|---|
| 1 | Logs, WATCH: `/aws/sagemaker/Endpoints/accelya-m8-darshan-refund-risk` | retention **never expires** | **Change to 14 days**, as code: add an `AWS::Logs::LogGroup` with that name and `RetentionInDays: 14` to `day8/template.yaml` (SageMaker creates the group itself otherwise, outside CloudFormation). Not applied today: it's the given Day 8 template | Every other group is 7 or 14 days; this one grows forever at $0.03/GB-month, and it holds the serving container's logs, which nobody reads after the incident window. Small now (0 KB), but "forever" is the only setting that never stops costing |
| 2 | S3, WATCH: `accelya-m4-darshan-<acct>` | **no lifecycle rules** | **Change:** expire `raw/` and `quarantine/` after 90 days; keep `validated/` and `manifests/` for the settlement retention period, which the settlement owner must set (e.g. 13 months for a full annual cycle), then expire. Same pattern as the m8 bucket's 5 rules | The bucket holds whole ticket-issue files (PNR, fare, agency) and everything is kept forever, so it is cost AND data-retention risk. I couldn't read the S3 storage price, so the decision rests on retention, not on a dollar figure |
| 3 | Lambda, CHECK: `accelya-m4-darshan-processor` | 256 MB, 60 s | **Keep 256 MB** | Measured max 95 MB, 625 ms. 128 MB would fit the memory but halves the CPU (CPU scales with memory) and makes the file parse slower; a few files a day is far inside the 400,000 GB-s free tier |
| 4 | Lambda, CHECK: `accelya-m8-darshan-refund-decider` | 512 MB, 30 s | **Keep 512 MB for now**, test 256 MB under load | Measured max 107 MB; the 2.4 s is mostly waiting on the model, not CPU. At 2,000/day: 2,000 / 5 per batch = 400 invocations/day = 12,000/month × ~2.4 s × 0.5 GB ≈ **14,400 GB-s/month**, 3.6 % of the free 400,000 |
| 5 | SQS, CHECK: `refund-events.fifo` | 269 empty receives in 24 h | **Keep** | The event source mapping long-polls even when empty: 269 × 30 ≈ 8,100 requests/month, under 1 % of the 1 million free requests |
| 6 | CloudWatch, CHECK: 7 alarms, `Accelya/Refunds` 8 custom metrics | — | **Keep** | Alarms bill per metric they read: inference-error-rate 4, batch-failures 3, decider-errors 2, task-failed 1, m8 three × 1 = **13 alarm metrics × $0.10 = $1.30/month** (≈ $0.30 after the 10 free). 8 custom metrics × $0.30 = $2.40/month only while they're published (inside the 10 free) |

**The biggest line at 2,000 cancellations a day, and the biggest at zero traffic:**
- **2,000/day:** of the lines I could price, the logs are small: 2,000 × 2.0 KB × 30 ≈ 120 MB/month ≈ **$0.06**
  ingestion, Lambda is inside the free tier, so the **custom metrics, ≈ $2.40/month**, are the biggest priced line. The
  model endpoint is probably bigger (2,000 serverless inferences a day at 2,048 MB, billed per second), but I couldn't
  read the SageMaker price table, so I don't claim a number for it.
- **Zero traffic:** the **alarms, $1.30/month** (13 alarm metrics), because they are billed whether or not anything
  happens. The serverless endpoint, Lambda, Fargate and SQS polling cost nothing idle (SQS polling stays inside the free
  tier); custom metrics bill only for months they're published.

**One setting that trades cost against an alarm or a log you need, and where you drew the line:**
The **decider's log retention (7 days)**. Shorter is cheaper, but the logs are the only place the dead-letter trail
and `refund.decided` lines live, and a refund dispute or a slow DLQ incident can surface days later. At ~2 KB per
cancellation the whole month costs cents, so I would not go below 7 days, and I'd raise it to 14 to match the
processor: the decisions themselves are kept long-term in S3 (`decisions/`), so the logs only need to cover the
incident window, not the audit trail.

```
Logs: ingestion and storage are billed per GB; retention is the storage decision
  OK     logs        /aws/lambda/accelya-m4-darshan-processor  retention 14 days, stored 0 KB
  OK     logs        /ecs/accelya-m5-darshan-enrich  retention 14 days, stored 0 KB
  OK     logs        /aws/codebuild/accelya-m5-darshan-imagebuild  retention 7 days, stored 0 KB
  OK     logs        /aws/lambda/accelya-m8-darshan-refund-decider  retention 7 days, stored 0 KB
  WATCH  logs        /aws/sagemaker/Endpoints/accelya-m8-darshan-refund-risk  retention NEVER EXPIRES, stored 0 KB
Lambda: billed per request and per GB-second (memory x duration)
  CHECK  lambda      accelya-m4-darshan-processor  256 MB, timeout 60 s, x86_64 - is the memory sized from the REPORT lines (insights.py lambda_health)?
  CHECK  lambda      accelya-m8-darshan-refund-decider  512 MB, timeout 30 s, x86_64 - is the memory sized from the REPORT lines (insights.py lambda_health)?
SQS: billed per request - an event source mapping polls even when the queue is empty
  CHECK  sqs         accelya-m8-darshan-refund-events.fifo  269 empty receives in 24 h (the Lambda poller's long-polling; free-tier sized?)
Containers: ECR storage per GB-month; Fargate per vCPU and GB per second while a task runs
  OK     ecr         1 image(s), 108 MB, lifecycle policy set
  CHECK  fargate     accelya-m5-darshan-enrich:1  cpu 512, memory 1024 MB - sized from the job's own manifest?
Athena: billed per TB scanned
  OK     athena      workgroup accelya-m5-darshan: cut-off 105 MB per query
Model: a serverless endpoint is billed per request and per GB-second of inference; idle costs nothing
  CHECK  sagemaker   serverless, 2048 MB, max concurrency 5 - memory sets the price per second AND the cold start
S3: storage per GB-month; lifecycle rules decide how long data is paid for
  WATCH  s3          accelya-m4-darshan-590183761361  NO lifecycle rules: everything is kept (and paid for) forever
  OK     s3          accelya-m5-darshan-590183761361  1 lifecycle rule(s)
  OK     s3          accelya-m8-darshan-refund-data-590183761361  5 lifecycle rule(s)
CloudWatch: custom metrics per metric-month, alarms per metric, dashboards beyond the free ones
  CHECK  metrics     Accelya/Refunds: 8 custom metric(s) (one per name x dimension set x value)
  CHECK  alarms      7 alarm(s); a metric-math alarm is billed per metric it reads
2 WATCH line(s). Record each line's decision in day9/reviews/m9-cost-review.md.
```
