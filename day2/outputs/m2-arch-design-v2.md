# M2 - Cancellation refund decision: architecture design v2

**Status:** Draft for HITL review (`reviews/HITL_REVIEW-m2-arch.md`). **Supersedes:** `m2-arch-options-v1.md`.

**Closes:**
- AGENTS.md defects D1–D17 (`m2-arch-v1-agents-review.md`)
- Technical gaps T1–T16, security S1–S13, conventions C1–C11, best practices B1–B14 (`m2-arch-options-v1-review.md` and the review in chat)

The Gap → fix index in §13 maps every gap to its section.

**Region:** us-east-1. **Runtime:** Python 3.12, arm64. **IaC:** AWS SAM only. **Data:** synthetic only.
**Marker:** † = AWS behaviour stated from memory; check it in the AWS docs before building.

---

## 1. Requirements and service levels

| Item | Value | Source / status |
|---|---|---|
| Normal volume | 4,000 cancellations/day (120,000/month) | Prompt |
| Design peak | **2,000 cancellations in 10 minutes** (a widebody disruption: ~300 pnrs × several tickets) | **Proposed. Sign-off needed** (T11) |
| Ordering | Per `pnr`: no later event for a pnr is processed before an earlier one has a final outcome | Prompt; strengthened for the DLQ case (T3) |
| Decision values | `APPROVE`, `REJECT`, `MANUAL_REVIEW` only | Logging contract enum (D12). `PENDING_REVIEW` dropped |
| SLO-1 (decision) | 99% of valid cancellations decided ≤ 5 min after send; 100% ≤ 30 min outside disruption peaks | Proposed (B1) |
| SLO-2 (reporting) | 100% of the previous day's decisions in the lake by 03:00 UTC, verified by count | Proposed (T10) |
| SLO-3 (manual review) | Every `MANUAL_REVIEW` resolved ≤ 24 h | Proposed (T5) |
| Recovery | RPO ≤ 5 min within the region (PITR); RPO ≤ 24 h and RTO ≤ 4 h for a regional loss | Proposed (T13) |
| Lambda budget | 3 of the course's 10 functions; 256 MB each | AGENTS L14 |

---

## 2. Architecture

```
  Producer (booking / cancellation service)
      | SendMessage  (TLS, producer role only, MessageGroupId = pnr, MessageDeduplicationId = event_id,
      |               attribute correlation_id, body = cancellation event schema_version 2, no PII)
      v
  SQS FIFO  accelya-m2-<L>-cancellations.fifo        (high-throughput mode, KMS CMK, retention 4 d)
      |   redrive: maxReceiveCount 10 -> accelya-m2-<L>-cancellations-dlq.fifo  (transient failures only)
      | event source mapping: batch 10, window 1 s, ReportBatchItemFailures, max concurrency 20
      v
  Lambda accelya-m2-<L>-refund-decision  (Python 3.12 arm64, 256 MB, timeout 30 s, X-Ray active)
      |  1 validate (schema v2, ranges, currency)          -> invalid  => PARK (below)
      |  2 parked pnr?  GetItem PNR#<pnr>                  -> parked   => forward to parked queue
      |  3 rules from AppConfig (by issue_date)            -> decision, refund_rule_id, rules_version
      |  4 TransactWriteItems (one atomic write):
      |       Put   DECISION#<event_id>  if not exists     (duplicate event  => success, no-op)
      |       Put   TICKET#<ticket_number> if not REFUND_APPROVED (2nd refund => REJECT R-DUPLICATE)
      |       Update DAY#<settlement_date> count + 1       (completeness counter)
      |  PARK = Put PNR#<pnr> status PARKED + SendMessage to parked queue (same MessageGroupId), then report success
      v
  DynamoDB accelya-m2-<L>-refunds  (on-demand + warm throughput, KMS CMK, PITR, deletion protection, TTL)
      |  GSI1 settlement_date + decided_at  (settlement lookups)
      |  GSI2 review_status + decided_at    (sparse: only OPEN manual reviews)
      | DynamoDB Streams NEW_AND_OLD_IMAGES   <-- the "outbox": publishing comes from the stream, never a 2nd write in the Lambda
      v
  EventBridge Pipe accelya-m2-<L>-decisions-pipe  (filter: DECISION# records, INSERT or MODIFY; DLQ pipe-dlq)
      v
  EventBridge bus accelya-m2-<L>-refunds   detail-type refund.decided.v1 / refund.resolved.v1   (archive 30 d)
      |-- rule lake      -> Firehose accelya-m2-<L>-decisions -> S3 lake (Parquet, partition settlement_date)
      |-- rule payments  -> SQS accelya-m2-<L>-payments  (owned by the payments team; APPROVE only)
      |-- rule notify    -> SQS accelya-m2-<L>-notifications (future; ids only, no PII)

  S3 accelya-m2-<L>-decisions-lake  --Glue table (projection)-->  Athena workgroup accelya-m2-<L>-settlement
      view refund_decisions_latest  (one row per event_id: latest version)

  EventBridge Scheduler 03:00 UTC -> Lambda accelya-m2-<L>-settlement-report
      Athena count(distinct event_id) for yesterday  ==  DAY#<date>.count ?  -> report CSV (+ bsp_cycle totals)
      mismatch -> report marked INCOMPLETE + log report.incomplete -> alarm

  Lambda accelya-m2-<L>-refund-ops   (invoked by the reviewer role, or by Scheduler hourly)
      resolve_review(event_id, decision, reason)  -> UpdateItem DECISION# (MODIFY -> stream -> bus)
      release_pnr(pnr)                            -> move that pnr's parked messages back in order, clear PNR#
      check_review_sla()                          -> Query GSI2 for OPEN older than 24 h -> log review.sla_breached

  CloudWatch alarms (14) + 2 composites -> SNS accelya-m2-<L>-alerts (CMK) -> on-call email (parameter) / Chatbot
  AppConfig accelya-m2-<L>-refund-rules  (validated JSON, gradual rollout, rollback on alarm)
  AWS Backup plan: daily DynamoDB backup + copy to us-west-2 (deviation from AGENTS L12, needs approval)
```

### 2.1 Why these choices (short)
- **Stream → Pipe → bus as an outbox (new):**
  - In v1, writing to DynamoDB and then publishing from the Lambda would be a dual write. If the publish failed after the write, a retry would see "duplicate", skip, and **never publish**.
  - Publishing from the table's change stream means every committed decision is published at least once.
  - The bus then feeds both the lake and the payments team.
- **One table, typed keys:** decisions, ticket guards, pnr park markers and daily counters must change **atomically** in one `TransactWriteItems`. That is only possible inside one table.
- **Park instead of DLQ for bad data (T3):**
  - Malformed or invalid events are not retried; they are moved to the parked queue, and the pnr is marked PARKED.
  - Every later event for that pnr follows it into the parked queue, in order.
  - Release replays them in order. So the ordering guarantee survives a bad record.
  - The DLQ is kept only for *transient* failures that ran out of 10 attempts (AWS outage-type events), and has its own alarm.
- **Rules in AppConfig (T12):** a rule change is a validated config deploy with rollback, not a code deploy. Rules pick their version by the ticket's `issue_date`.

---

## 3. Service boundaries: all hops (AGENTS L29, closes D3 / C8)

```
H1 Producer -> SQS FIFO (cancellations)
1 Push/pull : Push. sqs:SendMessage.
2 Sync/async: Sync for the ack (<100 ms); async for the decision.
3 Payload   : Cancellation event schema_version 2 (§4.1). Owner: producer team + Accelya RA; additive changes only;
              breaking change = new schema_version handled side by side. MessageGroupId = pnr, DedupId = event_id.
4 Role      : Producer role: sqs:SendMessage on the queue ARN; kms:GenerateDataKey/Decrypt on the CMK.
              Queue policy denies every other principal and any request without TLS.
5 Failure   : SDK retries with jitter. The producer keeps each event until acked and can replay by event_id (DR, §10).
6 Corr. ID  : Message attribute correlation_id (producer mints it if missing).

H2 SQS FIFO -> Lambda refund-decision
1 Pull (event source mapping).  2 Async; Lambda timeout 30 s, visibility timeout 180 s (6x).
3 SQS event Records[] (AWS-owned). Reads attributes.MessageGroupId (= pnr) even when the body is unreadable.
4 Lambda role: sqs:ReceiveMessage, DeleteMessage, GetQueueAttributes on the queue ARN; kms:Decrypt on the CMK.
5 Batch item failures (FIFO: the failed record and every later record in its group). Transient errors only;
  after 10 receives -> DLQ (H5). Invalid data never fails the batch: it is parked (H4).
6 messageAttributes.correlation_id, or mint "m2-<uuid>"; on every log line with message_id.

H3 Lambda refund-decision -> DynamoDB (TransactWriteItems)
1 Push.  2 Sync; SDK timeout 3 s, standard retry mode.
3 Decision record v2 (§4.2) + ticket guard + day counter; written in one transaction.
4 dynamodb:TransactWriteItems is checked as PutItem/UpdateItem/ConditionCheckItem on the table ARN† -> grant
  PutItem, UpdateItem, ConditionCheckItem, GetItem on arn:aws:dynamodb:us-east-1:${AWS::AccountId}:table/accelya-m2-<L>-refunds.
5 TransactionCanceled with reason ConditionalCheckFailed on DECISION# = already processed -> success.
  On TICKET# = second refund -> write REJECT R-DUPLICATE (no ticket update). Throttling/5xx -> batch item failure (retry).
6 correlation_id attribute on the decision record.

H4 Lambda refund-decision -> SQS FIFO (parked)   [PARK]
1 Push. sqs:SendMessage.  2 Sync.
3 The original body unchanged, same MessageGroupId (pnr), DedupId = event_id, attributes correlation_id + park_reason.
4 sqs:SendMessage on the parked queue ARN only.
5 Ordering inside H2: (a) Put PNR#<pnr> PARKED (conditional), (b) SendMessage, (c) report success for the record.
  If (b) fails -> batch item failure (retried; (a) is idempotent). If the body has no readable pnr, MessageGroupId is used.
6 correlation_id attribute is copied.

H5 SQS FIFO -> DLQ (redrive policy)
1 Push (SQS-internal).  2 Async.  3 Message unchanged.  4 Redrive policy on the source queue; DLQ policy allows only it.
5 Alarm DLQ depth > 0 (§7). Runbook R2: fix the cause, then redrive with StartMessageMoveTask† in the original order;
  while redriving, the pnrs concerned are PARKED to keep order.
6 Unchanged message attributes.

H6 DynamoDB Streams -> EventBridge Pipe
1 Pull (the Pipe polls the shard).  2 Async.
3 Stream record NEW_AND_OLD_IMAGES. Filter: pk begins_with "DECISION#" AND eventName IN (INSERT, MODIFY).
4 Pipe role: dynamodb:DescribeStream, GetRecords, GetShardIterator on the stream ARN (no ListStreams, D7); kms:Decrypt.
  Trust policy condition aws:SourceAccount + aws:SourceArn (confused deputy, S5).
5 Retry 185 times / 1 h max age†, then DLQ accelya-m2-<L>-pipe-dlq (alarm). Records live 24 h on the stream.
6 correlation_id from NEW_IMAGE, mapped into the event detail by the input transformer.

H7 EventBridge Pipe -> EventBridge bus
1 Push (events:PutEvents).  2 Sync for the Pipe.
3 refund.decided.v1 (INSERT) / refund.resolved.v1 (MODIFY with review_status RESOLVED); detail = §4.3, no PII.
4 Pipe role: events:PutEvents on the bus ARN.  5 Pipe retry + pipe-dlq.  6 detail.correlation_id.

H8 Bus -> Firehose (rule lake)
1 Push (rule target).  2 Async.  3 detail only (input path $.detail).
4 Rule target role: firehose:PutRecord, PutRecordBatch on the delivery stream ARN.
5 EventBridge retries 24 h, then target DLQ accelya-m2-<L>-bus-dlq (alarm).  6 detail.correlation_id.

H9 Firehose -> S3 lake
1 Push.  2 Async; buffer 5 min / 64 MB.
3 Parquet. Dynamic partitioning on the record's settlement_date (not arrival time, T8):
  decisions/settlement_date=!{partitionKeyFromQuery:settlement_date}/
4 Firehose role: s3:PutObject, s3:AbortMultipartUpload on the lake bucket decisions/* and errors/*;
  glue:GetTable, GetTableVersions on catalog, database and table ARNs; kms:GenerateDataKey on the CMK.
5 24 h retry -> errors/ prefix. S3 event on errors/ -> SNS (alarm). Alarm DeliveryToS3.DataFreshness > 900 s.
6 correlation_id column.

H10 Bus -> payments SQS (rule payments)
1 Push.  2 Async.  3 refund.decided.v1 / refund.resolved.v1 with decision = APPROVE; consumers dedupe on event_id + version.
4 Queue policy: events.amazonaws.com sqs:SendMessage with aws:SourceArn = rule ARN.
5 Rule retry 24 h -> bus-dlq. The payments team owns its consumer and DLQ.  6 detail.correlation_id.

H11 Scheduler -> Lambda settlement-report (03:00 UTC daily)
1 Push.  2 Async.  3 {"settlement_date": "<yesterday>"} (template from the schedule's time).
4 Scheduler role: lambda:InvokeFunction on the report function ARN; trust condition aws:SourceAccount.
5 Scheduler retry 3 -> scheduler-dlq (alarm).  6 correlation_id = "rpt-<settlement_date>".

H12 Lambda settlement-report -> Athena / S3 / DynamoDB
1 Push.  2 Sync (poll GetQueryExecution, max 5 min; function timeout 6 min).
3 SQL on refund_decisions_latest for the date; GetItem DAY#<date>; writes reports/daily/<date>.csv and
  reports/bsp/<bsp_cycle>.csv with status COMPLETE or INCOMPLETE.
4 athena:StartQueryExecution, GetQueryExecution, GetQueryResults on the workgroup ARN; glue:GetTable/GetPartitions
  on catalog ARNs; s3:GetObject on lake decisions/*; s3:PutObject on reports/* and athena-results/*;
  dynamodb:GetItem on the table ARN; kms:Decrypt/GenerateDataKey on the CMK.
5 Count mismatch or query failure -> ERROR report.incomplete (error_type ReportIncomplete) -> alarm; rerun allowed (idempotent overwrite).
6 rpt-<settlement_date> on every log line.

H13 Reviewer role / Scheduler -> Lambda refund-ops
1 Push (lambda:Invoke by role accelya-m2-<L>-reviewer; Scheduler hourly for check_review_sla).  2 Sync for the reviewer.
3 {"action": "resolve_review"|"release_pnr"|"check_review_sla", ...ids, reason_code}. No free text with PII.
4 Reviewer role: lambda:InvokeFunction on the ops function ARN only (MFA required by the role's trust policy).
5 Validation error -> 4xx-style response + WARNING; conflicts (already resolved) -> idempotent no-op.
6 Caller passes correlation_id, or the function mints "ops-<uuid>".

H14 Lambda refund-ops -> DynamoDB / SQS (parked, cancellations)
1 Push.  2 Sync.
3 resolve: UpdateItem DECISION# (decision, review_status RESOLVED, resolved_by, reason_code, version + 1) and, on APPROVE,
  the TICKET# guard in the same transaction. release: receive from parked queue in order; for the released pnr,
  SendMessage to the cancellations queue and delete from parked; other pnrs' messages are returned (visibility 0); then
  delete PNR#. 
4 dynamodb:UpdateItem, TransactWriteItems parts, Query (GSI2), DeleteItem on the table/index ARNs;
  sqs:ReceiveMessage, DeleteMessage, ChangeMessageVisibility on parked; sqs:SendMessage on cancellations.
5 Partial release is safe to rerun: PNR# stays PARKED until the parked queue holds no message for that pnr.
6 correlation_id from the original message attributes is kept on re-send.

H15 CloudWatch alarm -> SNS -> people
1 Push.  2 Async.  3 Alarm state JSON (AWS-owned); alarm descriptions hold runbook ids, never PII or amounts.
4 Topic policy: cloudwatch.amazonaws.com sns:Publish with aws:SourceArn = alarm ARNs, aws:SourceAccount; topic encrypted with the CMK.
5 SNS retries delivery. A subscription that was never confirmed raises a check in the go-live list (§11).
6 Not in the alarm; runbook says search logs by message_id / correlation_id (§7.3).

H16 AppConfig -> Lambda refund-decision (rules)
1 Pull (Lambda calls appconfigdata:StartConfigurationSession / GetLatestConfiguration, cached 60 s).
2 Sync, timeout 2 s; on failure keep the last good rules in memory; cold start with no rules -> batch item failure (retry).
3 Rules JSON v2 (§6) validated by a JSON Schema validator at deploy time.
4 appconfig:StartConfigurationSession, GetLatestConfiguration on the application/environment/profile ARNs.
5 AppConfig deployment strategy Linear 20%/2 min with rollback on the decision Errors alarm.
6 Not applicable (config read); rules_version is stored on each decision record.

H17 AWS Backup -> us-west-2 vault
1 Push (Backup service).  2 Async.  3 DynamoDB backup.  4 Backup service role scoped to the table and both vault ARNs.
5 Backup job failure -> EventBridge rule -> SNS.  6 Not applicable.
```

---

## 4. Data contracts

### 4.1 Cancellation event, `schema_version` 2 (producer → queue)

| Field | Type | Rule |
|---|---|---|
| `schema_version` | string | `"2"` (new, T15) |
| `event_id` | string | `^[A-Za-z0-9-]{1,40}$`, unique per event |
| `event_type` | string | `cancellation` |
| `pnr` | string | `^[A-Z0-9]{6}$` |
| `ticket_number` | string | `^\d{3}-\d{10}$` |
| `airline_code` | string | 2 chars IATA |
| `fare_class` | string | 1 char |
| `od_pair` | string | `XXX-XXX` |
| `issue_date` | string | ISO date. **New: selects the rules version** |
| `journey_date` | string | ISO date |
| `departure_status` | string | `scheduled`, `departed`, `cancelled`, `delayed`, `rescheduled` |
| `no_show_flag` | bool | |
| `fare_amount` | string | Decimal, > 0, ≤ the per-currency limit in the rules |
| `currency` | string | ISO 4217, in the rules' allowed list |
| `agency_iata` | string | 8 chars (optional) |
| `cancellation_timestamp` | string | ISO UTC |

- **Removed in v2:** `passenger_name` and `contact_email` (S1, data minimisation). Notifications look the contact up from the pnr in the notification service.
- **During migration:** the handler ignores these two fields if present and never copies them.

### 4.2 DynamoDB table `accelya-m2-<L>-refunds` (one table, typed keys)

| Record | `pk` | Main attributes | TTL |
|---|---|---|---|
| Decision record | `DECISION#<event_id>` | `pnr, ticket_number, airline_code, fare_class, decision, refund_rule_id, refund_amount (string), currency, rules_version, settlement_date, bsp_cycle, decided_at, review_status (OPEN only when MANUAL_REVIEW), resolved_by, reason_code, version, correlation_id` | 400 days (`expires_at`) |
| Ticket guard | `TICKET#<ticket_number>` | `refund_status (REFUND_APPROVED), event_id, updated_at` | 400 days |
| Pnr park marker | `PNR#<pnr>` | `status PARKED, parked_at, park_reason, event_id` | none (removed on release) |
| Day counter | `DAY#<settlement_date>` | `decision_count` | 400 days |

- **Definitions (sign-off needed, T9):**
  - `settlement_date` = UTC date of the first decision.
  - `bsp_cycle` = ISO week of `settlement_date` (`2026-W48`), from the glossary.
  - A resolved review keeps its `settlement_date`. The payments team pays it in the cycle in which it was resolved (`refund.resolved.v1` carries `resolved_at`).
- **Money:** `refund_amount` is computed with `Decimal` and ROUND_HALF_UP to 2 dp, and stored as a string. In the lake it is `decimal(12,2)` (D11).
- **Vocabulary:** the table holds *records*. The word "item" appears only in AWS API names (D1).

### 4.3 Event `refund.decided.v1` / `refund.resolved.v1` (bus → consumers)
- **Fields:** `event_id, version, pnr, ticket_number, airline_code, fare_class, decision, refund_rule_id, refund_amount, currency, rules_version, settlement_date, bsp_cycle, decided_at, resolved_at?, correlation_id`. No PII.
- **Contract:** additive changes only. Consumers dedupe on (`event_id`, `version`).

### 4.4 Lake table and view
- **Table:** Glue database `accelya_m2_<L>_settlement` (a named exception to the hyphen rule, since Athena allows only `_`†; tagged `Name=accelya-m2-<L>-settlement-db`, D2).
- **Partitioning:** table `refund_decisions` partitioned by `settlement_date`, with partition projection (`projection.settlement_date.type=date`, `format=yyyy-MM-dd`, range `2026-11-01,NOW`). No crawler.
- **View `refund_decisions_latest`** (dedup + updates, T6/T7):
  ```sql
  SELECT * FROM (
    SELECT d.*, ROW_NUMBER() OVER (PARTITION BY event_id ORDER BY version DESC, decided_at DESC) AS rn
    FROM refund_decisions d) WHERE rn = 1
  ```
- **Upgrade path:** Firehose → Apache Iceberg table with `event_id` as the unique key† (upserts and time travel, no dedup view). Adopt it after it passes the sandbox check (§11).

---

## 5. Decision logic and error catalogue (AGENTS L24, D5/D6)

**Rule order (first match wins), from AppConfig, by `issue_date`:**

| Order | Rule id (`^R-[A-Z]{3,12}$`) | When | Decision | Refund % |
|---|---|---|---|---|
| 1 | `R-DUPLICATE` | ticket guard already `REFUND_APPROVED` | REJECT | 0 |
| 2 | `R-DISRUPTION` | `departure_status` in cancelled/delayed/rescheduled | APPROVE | 100 |
| 3 | `R-NOSHOW` | `no_show_flag` true | per rules config (70 in the handler-prompt variant) | |
| 4 | `R-DEPARTED` | `departure_status` = departed | REJECT | 0 |
| 5 | `R-FLEX` / `R-BUSINESS` / `R-SAVER` | fare family | APPROVE | 100 / 100 / 75 |
| 6 | `R-OVERLIMIT` | computed refund > per-currency limit | MANUAL_REVIEW | 0 until resolved |
| 7 | `R-UNKNOWN` | fare class in no family | MANUAL_REVIEW | 0 |

`R-AIRLINE-DISRUPTION` (handler prompt) is renamed `R-DISRUPTION`, because the old name fails the contract pattern (D12).

**Error catalogue:** every error is caught by type and logged at ERROR or WARNING with `boundary` + `error_type`, never `str(exc)`.

| Condition | Exception / check | Classification (`error_type`) | Action | Level, `boundary` |
|---|---|---|---|---|
| Body is not JSON | `json.JSONDecodeError` | `InvalidCancellation` | PARK | ERROR, `sqs->lambda` |
| Missing / bad field, unknown `schema_version` | validation function | `InvalidCancellation` | PARK | ERROR, `internal` |
| Amount ≤ 0, currency not allowed | validation function | `InvalidCancellation` | PARK | ERROR, `internal` |
| pnr already parked | `PNR#` record found | n/a | forward to parked queue | WARNING `cancellation.parked_follow`, `lambda->sqs` |
| Same `event_id` already decided | `TransactionCanceledException`, reason `ConditionalCheckFailed` on DECISION# | n/a | success (no-op) | INFO `cancellation.duplicate_event`, `lambda->dynamodb` |
| Ticket already refunded | same, on TICKET# | n/a | write REJECT `R-DUPLICATE` | WARNING `cancellation.duplicate_ticket`, `lambda->dynamodb` |
| Throttling / 5xx | `ClientError` codes `ProvisionedThroughputExceededException`, `ThrottlingException`, `InternalServerError`, `TransactionConflictException` | `DynamoDbTransient` | batch item failure (retry) | ERROR, `lambda->dynamodb` |
| Parked-queue send failed | `ClientError` on SendMessage | `ParkSendFailed` | batch item failure | ERROR, `lambda->sqs` |
| Rules unavailable at cold start | `ClientError` from AppConfig | `RulesUnavailable` | batch item failure | ERROR, `lambda->appconfig` |
| Anything else | not caught → invocation error | n/a (Lambda reports it) | whole batch retried | (platform error + alarm) |

---

## 6. Rules management (T12)

- **Config:** AppConfig application `accelya-m2-<L>-refunds`, profile `refund-rules`, hosted configuration.
- **Rules document:** `{ "version": "2026-11-25.1", "effective_from": "2026-12-01", "fare_families": {...}, "rules": [...], "limits": {"INR": "500000.00", "USD": "6000.00"}, "allowed_currencies": [...] }`.
  - The Lambda selects the newest ruleset whose `effective_from` ≤ the ticket's `issue_date`.
  - It keeps the last 3 rulesets in the document.
- **Validation:** a JSON Schema validator runs at deploy time, plus the rule-table test in CI (every rule id matches the pattern; percentages are 0–100; limits exist for every allowed currency).
- **Deployment:** Linear 20% every 2 minutes, rolled back automatically on alarm A3 (Lambda errors).
- **Audit:** `rules_version` is stored on every decision record. AppConfig keeps the deployment history.

---

## 7. Observability (AGENTS L21–24, D4/D5/D15/D17, B1–B3, B6)

### 7.1 Log lines (contract v1.1, no new keys needed)
- **Required on every line:** `ts, level, service, correlation_id, boundary, message`.
- **Services:** `accelya-m2-cancellation` (decision), `accelya-m2-refund-ops`, `accelya-m2-settlement-report`.
- **Optional keys used:** `event_id, event_type, message_id, pnr, ticket_number, airline_code, fare_class, refund_rule_id, decision, attempt, record_count, duration_ms, cold_start, bucket, key, error_type, error_code`.
- **Never logged:** body, names, emails, `fare_amount`, `refund_amount`, `rules_version`. `rules_version` and `settlement_date` are not in the contract, so they are not logged; adding them would need a contract PR.

| `message` | Level | `boundary` |
|---|---|---|
| `cancellation.received` | INFO | `sqs->lambda` |
| `cancellation.decided` | INFO | `lambda->dynamodb` |
| `cancellation.manual_review` | WARNING | `internal` |
| `cancellation.duplicate_event` / `cancellation.duplicate_ticket` | INFO / WARNING | `lambda->dynamodb` |
| `cancellation.invalid` / `cancellation.parked` / `cancellation.parked_follow` | ERROR / WARNING / WARNING | `sqs->lambda` / `lambda->sqs` |
| `batch.completed` (`record_count`, `duration_ms`) | INFO | `internal` |
| `review.resolved`, `review.sla_breached`, `pnr.released` | INFO / ERROR / INFO | `lambda->dynamodb` |
| `report.completed`, `report.incomplete` | INFO / ERROR | `lambda->athena` |

- **Retention:** SAM parameter `LogRetentionDays`, 7 in the sandbox and 90 in prod.
- **CI gate:** `check_logs.py` runs on test output.

### 7.2 Alarms (all → SNS `accelya-m2-<L>-alerts`; descriptions name the runbook)

| # | Alarm | Threshold | SLO / why | Runbook |
|---|---|---|---|---|
| A1 | Cancellations DLQ visible | > 0 (5 min) | Transient failures ran out of attempts | R2 |
| A2 | Cancellations oldest message age | > 300 s for 2 × 5 min | SLO-1 | R1 |
| A3 | Decision Lambda Errors | > 0 (5 min) | Invocation errors; also the canary/AppConfig rollback trigger | R1 |
| A4 | Decision Lambda Throttles | > 0 | Concurrency limits | R1 |
| A5 | Parked queue visible | > 0 | A pnr is blocked; a passenger waits | R3 |
| A6 | Metric filter `cancellation.invalid` | > 0 | Bad producer data | R3 |
| A7 | Pipe DLQ visible | > 0 | Data will be lost after 24 h | R4 |
| A8 | Bus target DLQ visible | > 0 | Lake or payments missed events | R4 |
| A9 | Firehose `DeliveryToS3.DataFreshness` | > 900 s | SLO-2 | R4 |
| A10 | Metric filter `report.incomplete` | > 0 | SLO-2 | R5 |
| A11 | Scheduler DLQ visible | > 0 | Report or SLA check never ran | R5 |
| A12 | Metric filter `review.sla_breached` | > 0 | SLO-3 | R6 |
| A13 | Firehose `errors/` objects (S3 event → SNS) | any | Conversion failures | R4 |
| A14 | AWS Backup job failed (EventBridge → SNS) | any | Recovery | R7 |
| C1 | Composite "decision path unhealthy" | A1 or A2 or A3 or A5 | One page instead of four | R1 |
| C2 | Composite "reporting unhealthy" | A7 or A8 or A9 or A10 | | R4 |

All alarms use `TreatMissingData = notBreaching`.

### 7.3 Dashboard, tracing, runbooks
- **Dashboard `accelya-m2-<L>-refunds`:**
  - decisions per minute by decision
  - queue age
  - parked count
  - open reviews
  - lake freshness
  - report status
- **Tracing:** X-Ray active tracing on all 3 Lambdas (tracing is outside the log contract, so no log keys are added).
- **Runbooks:** R1 decision path, R2 DLQ redrive, R3 parked pnr release, R4 reporting pipeline, R5 report rerun, R6 review backlog, R7 restore.
- **Every runbook starts with:** CloudWatch Logs Insights on `message_id` / `correlation_id`.

---

## 8. Infrastructure as code (AGENTS L12, D13/C1)

One SAM template, `day2/template.yaml`. Parameters:
- `LearnerId`, `Env`
- `LogRetentionDays`
- `AlertEmail`, a parameter, never in code (D10)
- `UseCmk` (true in prod)
- `EnableBackupCopy`

| Resource | Type |
|---|---|
| Queues (cancellations, DLQ, parked, payments, notifications, pipe/bus/scheduler DLQs) | `AWS::SQS::Queue` + `AWS::SQS::QueuePolicy` |
| 3 functions | `AWS::Serverless::Function` (arm64, `AutoPublishAlias: live`, `DeploymentPreference` with **own role**, D8) |
| Table | `AWS::DynamoDB::Table` (streams, PITR, TTL, deletion protection, warm throughput†) |
| Pipe | `AWS::Pipes::Pipe` |
| Bus, rules, archive | `AWS::Events::EventBus`, `AWS::Events::Rule`, `AWS::Events::Archive` |
| Firehose | `AWS::KinesisFirehose::DeliveryStream` |
| Buckets (lake, reports + athena-results) | `AWS::S3::Bucket` + `AWS::S3::BucketPolicy` |
| Glue database, table, view | `AWS::Glue::Database`, `AWS::Glue::Table` (view via `AWS::Athena::NamedQuery` run once in CI) |
| Athena workgroup | `AWS::Athena::WorkGroup` (enforced config, 10 GB/query limit, encrypted results) |
| Schedules | `AWS::Scheduler::Schedule` |
| Rules config | `AWS::AppConfig::Application`, `Environment`, `ConfigurationProfile`, `DeploymentStrategy` |
| Alarms, dashboard, metric filters | `AWS::CloudWatch::Alarm`, `CompositeAlarm`, `Dashboard`, `AWS::Logs::MetricFilter`, `AWS::Logs::LogGroup` |
| Alerts | `AWS::SNS::Topic` + `TopicPolicy` + `Subscription` |
| Key | `AWS::KMS::Key` + `Alias` (when `UseCmk`) |
| Backup | `AWS::Backup::BackupPlan`, `BackupVault`, `BackupSelection` |

- **Naming:** every resource is `accelya-m2-<L>-…`. The Glue database is the documented exception (§4.4).
- **Tags on everything:** `module=m2`, `learner=<L>`, `env`, `owner`, `cost-centre` (B7).
- **ARNs** come from `!Sub`/`!GetAtt`. There are no literal account ids (D10).
- **Environments:** prod runs in its own account. Branch `day2-<learner-id>`; PR only when asked (C11).

---

## 9. Security (S1–S13, D7–D10)

| Control | Design |
|---|---|
| Data minimisation | Event v2 has no passenger name or email (§4.1). Nothing downstream ever holds PII |
| Queue access | Queue policies: only the producer role can send, only the decision Lambda can receive. The parked queue and DLQ can be read only by the `refund-ops` role and a break-glass role. Retention: main 4 d, DLQ 14 d, parked 14 d |
| TLS | `aws:SecureTransport = false` → Deny on every queue, topic and bucket |
| Encryption | One customer-managed key per environment, `alias/accelya-m2-<L>-refunds` (table, queues, topic, lake, reports, Athena results). Key policy grants per role (S7). Sandbox: `UseCmk=false`, using AWS-managed keys |
| S3 | Block Public Access (bucket and account), bucket-owner-enforced, versioning on the lake, deny non-TLS, deny unencrypted PUT (D9) |
| IAM | One role per function or hop, named actions, ARN-scoped; no `ListStreams`; own CodeDeploy role; trust policies use `aws:SourceAccount`/`aws:SourceArn` (S5) |
| Human access | `accelya-m2-<L>-reviewer` (invoke ops Lambda only, MFA). Break-glass role for DLQ/parked reads, logged by CloudTrail |
| Lake access | Settlement account: cross-account read on `refund_decisions_latest` through Lake Formation column grants in prod (no `pnr` for analysts who don't need it); bucket policy scoped to that account's role (S8) |
| Athena | Workgroup enforces settings and encrypted results; results expire after 30 days (S9) |
| Audit | CloudTrail (management events) + S3 data events on the lake bucket; `resolved_by`/`reason_code` on decisions; AppConfig history (S11) |
| Supply chain | Standard library + boto3 only; pinned `requirements.txt`; Lambda code signing in prod (S12) |
| Retention | DynamoDB TTL 400 d; lake → Glacier Instant Retrieval at 365 d, deleted at 10 y (**finance sign-off**); reports 7 y; logs by parameter (S13) |

---

## 10. Resilience and scale (T11, T13, B4, B5)

- **Scale:**
  - FIFO high-throughput mode.
  - Event source mapping maximum concurrency 20; FIFO parallelism is per pnr group, so a disruption with 300 pnrs spreads well.
  - DynamoDB on-demand with warm throughput sized for 2,000 decisions in 10 min (~3.3/s, 6 WRU each ≈ 20 WRU/s, far below limits).
  - Load test before go-live (§11).
- **Timeouts:** Lambda 30 s, visibility 180 s, batch window 1 s, DynamoDB SDK timeout 3 s.
- **Regional loss:**
  - PITR inside the region (RPO ≈ seconds).
  - Daily AWS Backup copy to us-west-2 (RPO 24 h), and SAM redeploy in us-west-2 (RTO 4 h).
  - Messages in flight are replayed by the producer by `event_id`; duplicates are made safe by the DECISION# condition.
  - **Deviation:** AGENTS L12 says us-east-1 only (the sandbox allows us-west-2). The DR copy needs explicit approval; `EnableBackupCopy=false` in the sandbox.

---

## 11. Testing and go-live checks (B11–B14)

| Test | What it proves |
|---|---|
| Rule table test (every rule, edge amounts, rounding) | Refund maths and rule order |
| `run_and_check.py` + `check_logs.py` | Lab checks and the logging contract |
| Contract test with producer fixtures (schema v2, v1 with PII ignored) | T15, S1 |
| Duplicate tests: same `event_id` twice; same `ticket_number` with two `event_id`s | T1, T2 |
| Park test: a bad event for pnr X, then a good one for pnr X → both parked; release → processed in order | T3 |
| Review test: MANUAL_REVIEW → resolve → `refund.resolved.v1` in the lake view as latest | T5, T6 |
| Report test: the counter and the Athena count match; inject a missing row → INCOMPLETE | T10 |
| Load test: 2,000 synthetic events in 10 min | T11, SLO-1 |
| Redrive and restore drills in non-prod | B12, T13 |
| Sandbox check: create Firehose, Pipe, Glue, AppConfig, Backup in the sandbox before building | B14 |
| Go-live: SNS subscriptions confirmed; dashboards exist; runbooks linked from alarms | B2 |

---

## 12. Cost (us-east-1 list prices from memory†, free tier ignored; **re-price in the AWS Pricing Calculator**)

### 12.1 Prod, 120,000 cancellations/month

| Component | Usage | Monthly |
|---|---|---|
| Lambda × 3 (arm64) | 120k decisions + ops + report | $0.12 |
| SQS (main + DLQ + parked + bus/pipe/scheduler DLQs) | ~1M requests, mostly empty long polls | $0.50 |
| DynamoDB writes | transaction of 3 writes (×2 WRU) + 2 GSIs ≈ 7 WRU × 120k | $0.55 |
| DynamoDB storage, PITR, stream | < 1 GB | $0.10 |
| Stream reads by the Pipe | ~2.6M read requests (≈1 poll/s, assumption) | $0.52 |
| EventBridge Pipe + bus + archive | ~125k events each | $0.25 |
| Firehose (ingest, Parquet, dynamic partitioning) | 0.6 GB (5 KB rounding), ~9k objects | $0.10 |
| S3 (lake, reports, versions, results) | < 1 GB, ~12k PUTs | $0.10 |
| Athena | ~3,000 queries × 10 MB minimum | $0.15 |
| AppConfig | ~600k config requests (cached) | $0.12 |
| KMS customer-managed key | 1 key + ~50k requests | $1.15 |
| CloudWatch alarms | 14 standard + 2 composite | $2.40 |
| CloudWatch metric filters | 4 custom metrics | $1.20 |
| CloudWatch Logs + dashboard | ~200 MB; 1 dashboard (within 3 free) | $0.10 |
| X-Ray | ~125k traces | $0.15 |
| CloudTrail S3 data events (lake) | ~50k events | $0.05 |
| AWS Backup + cross-region copy | < 1 GB | $0.10 |
| SNS, Scheduler, Glue Catalog | within free amounts | $0.00 |
| **Prod total** | | **≈ $7.70 / month** |

### 12.2 All environments
- **dev + test:** each ≈ $4/month (no customer-managed key, no backup copy, the same alarms).
- **All three environments:** **≈ $16/month**.
- **At 10x volume:** prod ≈ $14/month. Monitoring is a fixed cost; per-event cost grows linearly.

### 12.3 Where the money goes, and what was rejected
- **Monitoring and security (alarms, metrics, KMS):** about 60% of prod, and the same at any volume. That is the price of the SLOs.
- **Rejected:**
  - Athena DynamoDB connector or `Scan` reports: ~$70/month by year 2, and they compete with live writes.
  - Kinesis Data Streams: ≥ $11–29/month idle, and excluded by the non-goal.
  - Aurora Serverless v2: ≈ $45/month minimum, plus a VPC.
  - Glue crawlers: ~$2.20/month to re-learn a schema we own.
- **Not in the AWS bill:** reviewer time for MANUAL_REVIEW and on-call time. Both are larger than the AWS cost, and SLO-3 sizes them.

---

## 13. Gap → fix index

| Gap | Fixed in |
|---|---|
| T1 double refund per ticket | §2 step 4, §5 `R-DUPLICATE`, H3 |
| T2 duplicate event = success | §5 error catalogue, H3 |
| T3 ordering after failure | §2.1 park, H4, H5, H14, R3 |
| T4 nothing consumes the decision | §2 bus, H7, H10, §4.3 |
| T5 MANUAL_REVIEW workflow | GSI2, `refund-ops`, A12, SLO-3 |
| T6 updates missing from the lake | Pipe INSERT+MODIFY (H6), view (§4.4) |
| T7 duplicate rows in the lake | `refund_decisions_latest` (§4.4), Iceberg upgrade path |
| T8 partition by arrival time | Dynamic partitioning on the record (H9) |
| T9 `settlement_date` undefined | §4.2 definitions + `bsp_cycle` (D14) |
| T10 report completeness | `DAY#` counter, H11–H12, A10 |
| T11 peak untested | §1 design peak, §10, §11 load test |
| T12 rules need a code deploy | §6 AppConfig + `effective_from` |
| T13 no recovery targets | §1, §10, H17, A14 |
| T14 24 h stream expiry unseen | A7, R4 |
| T15 schema not enforced | §4.1 `schema_version`, validation, contract test |
| T16 no business validation | §4.1 ranges, `R-OVERLIMIT`, §5 |
| S1–S13 security gaps | §9 |
| C1–C11 / D1–D17 convention and AGENTS defects | §3, §4, §7, §8 (each one cited inline) |
| B1–B14 best practices | §1 SLOs, §7, §8 tags/accounts, §10, §11, §12 |

## 14. Decisions needed before build (blocking items on the HITL review)
1. The design peak (§1), the SLO values, and the `settlement_date` / `bsp_cycle` definitions (§4.2): settlement team.
2. Whether the producer drops `passenger_name` / `contact_email` (event v2): producer team.
3. The customer-managed KMS key and retention periods: finance / audit.
4. Firehose in light of the "No Kinesis" non-goal, and the us-west-2 DR copy against AGENTS L12: course lead.
5. Where rebooking events flow. If they share the FIFO queue for ordering, they need a consumer: this design decides **cancellations** only.
6. The no-show refund %: 0 (`refund_rules.json`) or 70 (handler prompt variant). Whichever is chosen, `expected_decisions.json` must change with it.
