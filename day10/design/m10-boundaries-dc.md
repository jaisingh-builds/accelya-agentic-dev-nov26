# Day 10 · Six service-boundary answers for the hops the capstone ADDS

Learner: `dc`  ·  Template: `docs/service-boundary-6q.md`  ·  Code: `day10/capstone/`

AGENTS.md: "Answer the six service-boundary questions for every hop you add." The hops *inside* the estate
(S3 -> processor, API Gateway -> SQS, SQS -> decider, decider -> DynamoDB / Firehose / SNS / SageMaker) are answered in
`docs/REFERENCE_ARCHITECTURE.md` §7 and were not changed. These are the **new** hops: the integration code that wires
Modules 4-8 together, the replay, and the queries.

> **Written after the code, not before**, as the template asks. These answers are a check on what was built, and they
> found gaps: see the "Finding" lines and the summary at the end.

"Laptop" = the learner's AWS profile (`AWS_PROFILE`), the only principal these scripts run as.

---

## A. capstone_flow.py -> S3 `raw/` (Module 4 bucket)  · step 2

| # | Answer |
|---|---|
| 1 | Push: the script uploads (`s3.upload_file`); S3 then pushes to the processor (Day 4 hop, unchanged). |
| 2 | Sync for the upload (blocked until S3 returns). Then the script **pulls**: it polls `manifests/business_date=<d>/<file>.manifest.json` every 5 s, timeout 300 s. |
| 3 | The Module 4 CSV: `pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata`. Owned and versioned by `validation_rules.json` (rule F-01 header). The file name carries the business date (`_YYYY-MM-DD`) and the run. |
| 4 | Laptop: needs `s3:PutObject` on `raw/*`, `s3:GetObject` on `manifests/*`, and `s3:GetObject` (HeadObject) on `raw/*` for the re-run guard. |
| 5 | Rows checked locally with the processor's own `classify()` **before** upload: any non-`validated` row and the script exits, uploading nothing. After upload: a manifest that is not `accepted` with 6 validated and balanced -> exit 1. A used run id is refused before any write (C1). The processor's own failure path (2 async retries, then the m4 DLQ) is unchanged. |
| 6 | Object metadata `correlation-id=<run>-batch` -> the processor logs it on `file.received` / `zone.written` / `file.processed` and writes it on every output object. |

## B. capstone_flow.py -> S3 copy `validated/` m4 bucket -> m5 bucket ("wire 4 -> 5")  · step 3

| # | Answer |
|---|---|
| 1 | Push: the script calls `CopyObject` (server-side, no download). |
| 2 | Sync: one call, blocked until S3 confirms. |
| 3 | The validated CSV exactly as Module 4 wrote it (columns + `source_line`, `flags`); same key `validated/business_date=<d>/<file>` in both buckets. Owned by Module 4; Module 5's `enrich.py` reads it. |
| 4 | Laptop: `s3:GetObject` on `$B4/validated/*`, `s3:PutObject` on `$B5/validated/*`. |
| 5 | An error raises, and the script stops with a traceback. No retry beyond the SDK's default; re-copying is safe because it's the same key and the same bytes. |
| 6 | The object metadata `correlation-id=<run>-batch` is copied (CopyObject's default `MetadataDirective=COPY`), **but `enrich.py` never reads it**: the job takes its id from the environment (hop C). The batch -> job link is the shared **run prefix**, not a propagated id. **Finding:** in production the wire should pass the file's id on (for example an S3 event -> EventBridge -> RunTask with the id from the metadata). |

## C. capstone_flow.py -> ECS `RunTask` (Module 5 enrich on Fargate)  · step 4

| # | Answer |
|---|---|
| 1 | Push: the script starts the task. Then it **pulls**: `DescribeTasks` every 10 s until STOPPED. |
| 2 | RunTask is sync (returns the task ARN), and the job is async. The script waits up to 900 s for STOPPED. |
| 3 | No payload: config comes only from the environment (task definition + override `CORRELATION_ID`). Input = everything under `validated/` in `$B5` (the job rebuilds the whole curated dataset each run). |
| 4 | Laptop: `ecs:RunTask` on `$TD5`, `ecs:DescribeTasks` on `$CL5`, and `iam:PassRole` for the task's execution role and task role. The task role (Day 5) reads `validated/` and writes `curated/`. |
| 5 | `run_task` failures (capacity, ENI) -> exit with the reason. The container's exit code: 0 OK; 2 config, 3 no input, 4 imbalance, 1 other -> exit 1 with `stoppedReason`. No automatic retry (the reasons are not transient). On Day 9 the m9 `TaskFailedRule` alarms on the same exit codes. |
| 6 | Container env `CORRELATION_ID=<run>-job` -> on every enrich log line (`job.started` ... `job.finished`). |

## D. capstone_flow.py -> SageMaker endpoint (warm-up)  · step 5

| # | Answer |
|---|---|
| 1 | Push: `invoke_model.py --warm` calls `InvokeEndpoint` 2 × 5 in parallel. |
| 2 | Sync, per call (blocked until the model answers or the SDK times out). It wakes up to 5 instances, matching `MaximumConcurrency 5`. |
| 3 | The model's four features (a fixed synthetic sample from `invoke_model.py`); the response is a score. Versioned by `model_version` (`refund-risk-v1`). |
| 4 | Laptop: `sagemaker:InvokeEndpoint` on `$EP` only. |
| 5 | A non-zero exit -> the flow stops before sending any cancellation. That's deliberate: a cold endpoint turns APPROVEs into R-NOMODEL (Day 9 showed 7 of 8). |
| 6 | **None.** Warm-up calls carry no correlation id and write no decider log line. The flow's journal records the step as `<run>-warm`. That's acceptable: the warm-up is not business traffic. |

## E. capstone_flow.py -> API Gateway `/cancellations` (Modules 6-8)  · step 6

| # | Answer |
|---|---|
| 1 | Push: HTTPS POST, one per ticket. |
| 2 | Sync: blocked until API Gateway answers (15 s timeout); the decision itself is async, via SQS -> decider. |
| 3 | Day 6 `cancellation-event.v1.json`, `schema_version` 1.0, `fare_amount` as a string. `event_id = evt-<run>-<PNR>`: unique per run and stable on retry. The API validates the body, so a bad request gets a 400 and never reaches SQS. |
| 4 | Not IAM: the `x-api-key` header (`$KEY`) + usage plan. An API key identifies a caller but does not authenticate it (REFERENCE_ARCHITECTURE hop 1; production = SigV4). |
| 5 | A network drop: one retry with the **same** body and `event_id` (safe end to end: FIFO dedup + step 5b). An HTTP error is final for that ticket; any non-200 -> exit 1 at the end. **Finding:** the deployed API returns **200**; the reference says **202**. |
| 6 | Header `X-Correlation-Id: <run>-<PNR>` -> SQS attribute `correlation_id` -> every decider line, the decision record and the archive line. |

## F. replay.py -> S3 `archive/` (read)  · step 1

| # | Answer |
|---|---|
| 1 | Pull: `ListObjectsV2` + `GetObject` on the run's partitions only. |
| 2 | Sync. |
| 3 | Firehose GZIP JSON lines `{message_id, correlation_id, sent_timestamp, message_group_id, body}` (`day8/src/decider/archive.py`). `body` is the event byte for byte, so a replay matches the stored payload hash. |
| 4 | Laptop: `s3:ListBucket` (prefix `archive/`) + `s3:GetObject` on `archive/*` in `$B`. Reference hop 10: the replay **task role** gets exactly `s3:GetObject` on `archive/*`. |
| 5 | No events found -> exit with "wrong --date?". A line that doesn't parse is skipped (an invalid body has nothing to replay). Firehose's at-least-once duplicates collapse on `event_id`. |
| 6 | Read from each archive line: `correlation_id` (originals = `<run>-<PNR>`; earlier replays are filtered out by `-replay-`). |

## G. replay.py -> SQS FIFO `refund-events.fifo` (send)  · step 3

| # | Answer |
|---|---|
| 1 | Push: `SendMessage`, one per event. |
| 2 | Sync per message; processing is async (decider). The script then **pulls** Logs Insights every 20 s for outcomes (600 s timeout). |
| 3 | The archived body unchanged. `MessageGroupId` = the archived group (= PNR). A new `MessageDeduplicationId` per replay (else SQS drops it within 5 min). Attribute `correlation_id`. **Finding:** the reference (hop 10) says dedup id `rp-<run_id>-<event_id>` and send order `(pnr, cancellation_timestamp, event_id)`; the code uses a sha256 and SQS `sent_timestamp` order. |
| 4 | Laptop: `sqs:SendMessage` on `$Q`. **Finding:** the queue has **no queue policy**, so any principal with an IAM grant can send and skip the API's schema. The reference (hop 2) allows only the API integration role and the replay task role (backlog #3). |
| 5 | SendMessage errors raise. The decider's path: 5b skips completed events (`refund.duplicate_skipped`), re-emits un-emitted ones; ×5 then DLQ. The script judges only after **every** replayed event has an outcome; a missing one -> CHANGED, exit 1. |
| 6 | New attribute `correlation_id=<run>-replay-<HHMMSS>-<PNR>`: filterable, and still under `<run>-` so the reconciliation counts it as a 2nd delivery of the same event. |

## H. replay.py -> DynamoDB + S3 `decisions/` + CloudWatch Logs (fingerprint and outcome reads)  · steps 2, 4, 5

| # | Answer |
|---|---|
| 1 | Pull: `BatchGetItem` (run keys only), `GetObject` (`decisions/` run partitions), `StartQuery` / `GetQueryResults`. |
| 2 | Sync (Logs Insights polled every 2 s per query). |
| 3 | `refund-idempotency` items (key `event_id`), `ticket-state` items (key `ticket_number`), decision records (JSON lines), log rows `{event_id, message, n}`. Canonical JSON (sorted keys) -> sha256 per set. |
| 4 | Laptop: `dynamodb:BatchGetItem` on the two tables; `s3:GetObject` on `decisions/*`; `logs:StartQuery`, `logs:GetQueryResults` on the decider log group. All read-only. |
| 5 | `UnprocessedKeys` retried until empty. ConsistentRead on DynamoDB. The Firehose buffer is waited out (90 s) before the "after" read. |
| 6 | The outcome query filters on the replay's correlation prefix. |

## I. athena10.py -> Athena -> Glue catalog -> S3 (Lab 2 queries)

| # | Answer |
|---|---|
| 1 | Pull: `StartQueryExecution` and polling for the state (Day 5 runner). |
| 2 | Async query, sync wait. The workgroup's 100 MB scan cut-off bounds every query. |
| 3 | Tables `archive`, `decisions`, `curated_tickets` (m10 stack, partition projection). `{run}` is the only parameter; money is `DECIMAL(12,2)`. |
| 4 | Laptop: `athena:StartQueryExecution` / `GetQueryExecution` / `GetQueryResults` in workgroup `$WG10`; `glue:GetTable` / `GetDatabase`; `s3:GetObject` on `archive/*`, `decisions/*`, `curated/*`; `s3:PutObject` on the workgroup's result location. |
| 5 | FAILED/CANCELLED -> the reason is printed and exit 1. Read-only, so a re-run is always safe. |
| 6 | The run id in the SQL (`correlation_id LIKE '<run>-%'`, `source_key LIKE '%_<run>.csv'`), and the Athena query id printed with every result. |

---

## What these answers found (to fix or to backlog)

| # | Finding | Hop | Where it goes |
|---|---|---|---|
| 1 | Every new hop runs as the **learner's profile**: no dedicated roles. Production: a capstone-runner role with exactly the actions listed under question 4 of A-E, and the replay as a Fargate task with the reference hop 10 task role (`s3:GetObject archive/*`, `sqs:SendMessage` on one queue) | all | backlog (new) |
| 2 | `refund-events.fifo` has no queue policy | G | backlog #3 |
| 3 | Replay dedup id and send order differ from the reference hop 10 | G | fix in `replay.py` |
| 4 | The batch -> job correlation is the shared run prefix, not a propagated id | B | backlog (trace note §1 already names it) |
| 5 | The API answers 200, not 202 | E | backlog (estate, Module 6) |
