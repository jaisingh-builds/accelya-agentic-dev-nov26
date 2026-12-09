# Review against AGENTS.md - Option 1 (SQS FIFO + Lambda + DynamoDB Streams + EventBridge)

**Artefact:** `day2/outputs/m2-arch-variants-darshan.md` (Option 1, lines 33-109; comparison lines 259-270)
**Reviewer:** darshan
**Date:** 2026-11-25
**Module / Lab:** M2 / Lab 1
**Baseline:** `AGENTS.md`, `docs/service-boundary-6q.md`, `docs/LOGGING_CONTRACT.md`, `docs/logging-contract.json`,
`day2/data/refund_rules.json`, `day2/data/cancellation_events.json`, `day2/src/cancellation/handler.py` (spec docstring)

`Lnn` = line number in `day2/outputs/m2-arch-variants-darshan.md`.

---

## Summary

| AGENTS.md rule | Status | Defects |
|---|---|---|
| Domain vocabulary | Partial | A1-A2 |
| Platform (region, SAM, Lambda budget, no public S3) | Fail | P1-P4 |
| Resource naming `accelya-m<module>-<learner>-` | Fail | N1 |
| IAM: named actions on ARN-scoped resources | Fail | I1-I4 |
| No secrets / config from env vars | Partial | S1 |
| Logging contract | Fail | L1-L5 |
| Never log payloads / PII | Fail | D1-D3 |
| Every error path explicit (specific exception, ERROR + boundary + error_type) | Fail | E1-E9 |
| Money is Decimal ROUND_HALF_UP | Fail | M1-M3 |
| No speculative abstraction | Fail | X1-X3 |
| Six service-boundary questions for every hop | Fail | B1-B6 |
| Business requirements from the prompt (ordering, exactly-once, visibility) | Fail | R1-R6 |

**Verdict: REVISE** - 15 of 15 rule areas have at least one defect; R1, R2, R3, E2 are release blockers (double refund / lost ordering).

---

## 1. Domain vocabulary

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| A1 | L91 | Payload names `ticket` instead of `ticket_number`; `settlement_date`, `airline_code` absent from every payload. | Contract drift between hops; settlement consumer cannot partition or filter by `settlement_date` / `airline_code`. | Name payload fields with glossary terms: `event_id, pnr, ticket_number, airline_code, fare_class, decision, refund_rule_id, refund_amount, currency, settlement_date`. |
| A2 | L73 | `amounts` is an undefined generic field. | Ambiguity whether `fare_amount`, `refund_amount` or both are stored; consumers guess. | Store `refund_amount` (string) + `currency`; store `fare_amount` only if settlement needs it. |

## 2. Platform

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| P1 | L33-47 | No IaC named; AWS SAM not mentioned. | Click-ops or ad-hoc CLI; drift; not reproducible in review. | State "deployed with one SAM template"; list every resource as a SAM/CFN logical id. |
| P2 | L39, L41, L46 | 3 Lambdas (Router, Processor, Notifier) for one flow, against a course-wide budget of 10. | Lambda budget exhausted by later modules. | Keep 1 Lambda (`decide`); see X1-X3. |
| P3 | L47, L103 | S3 audit bucket: no Block Public Access, encryption, TLS-only policy, versioning/Object Lock. | Sandbox rule "no public S3 buckets" not demonstrably met; audit log can be overwritten or deleted. | Block Public Access on; SSE-KMS (or SSE-S3); bucket policy deny `aws:SecureTransport=false`; versioning + Object Lock (governance) on `decisions/`. |
| P4 | L41, L46 | Lambda memory/timeout not stated. | Can exceed the 2048 MB limit; visibility timeout cannot be sized (see E3). | Declare `MemorySize: 256`, `Timeout: 30` (or measured), region `us-east-1` explicitly. |

## 3. Resource naming

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| N1 | L55, L61, L67, L73, L85, L91, L97, L103 | Role names (`apigw-lambda-exec-role`, `lambda-sqs-send-role`, ...) and all resources lack the `accelya-m2-darshan-` prefix. One role per hop also splits a single Lambda's permissions across several "roles". | Name collisions between learners in the shared sandbox; cleanup and cost attribution impossible; a Lambda can only have one execution role, so the design is not implementable as written. | One execution role per function: `accelya-m2-darshan-decide-role`, `accelya-m2-darshan-pipe-role`. Resources: `accelya-m2-darshan-cancellations.fifo`, `accelya-m2-darshan-cancellations-dlq.fifo`, `accelya-m2-darshan-refund-decisions`, ... |

## 4. IAM

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| I1 | L55-L103 | No actions or ARNs listed for any hop (question 4 requires "minimum actions + resources"). | Implementer falls back to managed policies (`AmazonSQSFullAccess`, `AmazonDynamoDBFullAccess`) or `Resource: "*"` - direct AGENTS.md violation. | List per principal: decide: `sqs:ReceiveMessage, sqs:DeleteMessage, sqs:GetQueueAttributes` on queue ARN; `dynamodb:PutItem` / `dynamodb:ConditionCheckItem` on table ARN. Pipe: `dynamodb:DescribeStream, GetRecords, GetShardIterator, ListStreams` on stream ARN; `events:PutEvents` (or `sqs:SendMessage`) on target ARN; `sqs:SendMessage` on pipe DLQ ARN. Notifier: `s3:PutObject` on `arn:aws:s3:::<bucket>/decisions/*`. |
| I2 | L55, L97 | API Gateway and EventBridge rules are given IAM "roles" for Lambda invoke. They invoke via the Lambda resource-based policy. | Role created but unused; real permission (resource policy) is undocumented and may be added without `SourceArn`. | Document `lambda:InvokeFunction` resource policy with `aws:SourceArn` = API stage ARN / rule ARN and `aws:SourceAccount`. |
| I3 | L85, L91 | Pipe role trust policy has no confused-deputy condition. | Any pipe in the account could assume the role. | Trust `pipes.amazonaws.com` with `aws:SourceAccount` and `aws:SourceArn` = pipe ARN. |
| I4 | L40, L42, L47 | KMS permissions absent although queues/bucket/table should be encrypted. | First deploy with a CMK fails with `KMS.AccessDeniedException`; temptation to drop encryption. | Add `kms:GenerateDataKey` (producers) and `kms:Decrypt` (consumers) on the specific key ARN, or use AWS-owned keys (SSE-SQS, SSE-S3) and say so. |

## 5. Secrets and configuration

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| S1 | L39-L46 | No mention that queue URL, table name, bus name, bucket name, rules version come from environment variables. | Names hard-coded in handlers; account id leaks into code via ARNs/URLs. | Env vars set by SAM `!Ref`/`!GetAtt`: `QUEUE_URL`, `TABLE_NAME`, `BUCKET_NAME`, `RULES_VERSION`, `SERVICE_NAME=accelya-m2-cancellation`. |

## 6. Logging contract

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| L1 | L55, L61, L67, L73, L79, L85, L91, L97, L103 | `event_id` is used as the correlation ID on every hop. The contract requires a separate `correlation_id` from the message attribute / object metadata, minted only if absent. | `correlation_id` missing from log lines -> `check_logs.py` NON-CONFORMANT -> Observability capped at 1. Retries of the same business event cannot be distinguished from separate requests. | Carry `correlation_id` explicitly: HTTP header `X-Correlation-Id` -> SQS message attribute `correlation_id` -> DynamoDB attribute -> stream `NEW_IMAGE` -> Pipe input transformer `detail.correlation_id` -> Lambda -> S3 metadata `x-amz-meta-correlation-id`. Log `event_id` and `message_id` as separate keys. |
| L2 | L55 | "`event_id` in header" - header name and mint rule undefined. | Each Lambda mints its own id; trace breaks at hop 1. | Header `X-Correlation-Id`; mint `m2-<uuid4>` at the first hop only if absent. |
| L3 | L79-L91 | DynamoDB Streams, Pipes and EventBridge write no application log lines. | No log line with the `correlation_id` for 3 hops; failures there are invisible. | Pipe log destination = CloudWatch, level `ERROR`, `IncludeExecutionData` off; alarm on Pipe/rule failure metrics (see E8). |
| L4 | all hops | `boundary` values not defined. | Inconsistent boundary names; regex in `logging-contract.json` violated (e.g. `API Gateway->Lambda`). | Fix the set: `apigw->lambda`, `lambda->sqs`, `sqs->lambda`, `lambda->dynamodb`, `dynamodb->pipes`, `pipes->events`, `events->lambda`, `lambda->s3`. |
| L5 | L105-L109 | No metrics or alarms. | DLQ fills silently; stream iterator age grows unseen; settlement team misses decisions. | Alarms: every DLQ `ApproximateNumberOfMessagesVisible > 0`; queue `ApproximateAgeOfOldestMessage`; Lambda `Errors`, `Throttles`; Pipe/stream iterator age; EventBridge `FailedInvocations`. EMF metric `decision_count` by `decision` (MANUAL_REVIEW spikes). |

## 7. PII and payload handling

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| D1 | L61 | "Full event" forwarded to SQS. Fixture events carry `passenger_name` and `contact_email`. | PII copied into SQS, DynamoDB, stream, EventBridge, S3 - five stores with different readers and retention; GDPR erasure becomes impossible against an immutable audit log. | Strip to an allow-list at ingress: `event_id, event_type, pnr, ticket_number, airline_code, fare_class, od_pair, journey_date, departure_status, no_show_flag, fare_amount, currency, cancellation_timestamp, seq`. |
| D2 | L38, L44 | API Gateway execution logging and Pipe execution-data logging not disabled. | Request body (names, emails, fare amounts) written to CloudWatch - direct AGENTS.md violation. | API Gateway: access logs only (no "full request/response data"). Pipe: `IncludeExecutionData: []`. No EventBridge archive, or archive with the PII-free payload only. |
| D3 | L41, L46 | Exception logging style not specified. | `logger.exception(e)` / `str(e)` logs raw exception messages that can contain the body. | Log `error_type=type(e).__name__` and `error_code` only, never `str(e)`. |

## 8. Error paths

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| E1 | L55 | "5xx to caller" - no distinction between client errors and dependency errors; no request validation. | Malformed events reach SQS and poison PNR groups; caller retries 4xx forever. | API Gateway request model (JSON schema) -> 400; `sqs:SendMessage` failure -> 503 with `Retry-After`; caller retries with the same `event_id`. |
| E2 | L61 | Hop 2 marked "Async" with "DLQ after retries". `SendMessage` is a synchronous call; a producer has no DLQ. | Assumed safety net does not exist; failed sends are lost if the Router returns 200. | Sync, SDK retries (standard mode, 3 attempts), then 5xx to caller; log ERROR `boundary=lambda->sqs`, `error_type` = botocore error code. |
| E3 | L67 | "Visibility timeout, then DLQ" - no `ReportBatchItemFailures`, no `maxReceiveCount`, no visibility timeout value, no FIFO stop-at-first-failure. | One bad record fails the whole batch (re-processing good records); or with partial batch and no stop rule, later events of the same PNR are processed before the failed one -> order broken. | ESM `FunctionResponseTypes: [ReportBatchItemFailures]`; on FIFO return the failed `messageId` and every later one (spec in `handler.py`); `maxReceiveCount: 3`; visibility timeout >= 6x function timeout; DLQ `accelya-m2-darshan-cancellations-dlq.fifo`. |
| E4 | L67 | Poison-message behaviour per PNR not designed. | A failing event blocks its PNR group until `maxReceiveCount`; once moved to DLQ, later events for that PNR are decided without it - order and possibly the refund outcome are wrong. | When a PNR has a message in the DLQ, mark `PNR#<pnr>` as `HELD`; later events for it go to `MANUAL_REVIEW` until redriven. Document the redrive runbook (DLQ retention 14 days max). |
| E5 | L73 | "Lambda retry, SQS redelivery" - `ConditionalCheckFailedException` (duplicate) not handled as success; throttling not classified. | Duplicate is retried until DLQ (false alarm), or - without a condition - silently overwritten (see R1). | Catch `ConditionalCheckFailedException` -> WARNING `cancellation.duplicate`, acknowledge. Catch `ProvisionedThroughputExceededException` / `ThrottlingException` -> batch item failure, ERROR with `error_type`. |
| E6 | L79 | "Stream retention 24h" is listed as the failure path. | Not a failure path; records expire after 24 h and are lost. | Remove; failure handling lives in the Pipe (E7). |
| E7 | L85 | "Pipe DLQ after retries" - retry count and record age not set (stream source default = retry until expiry). | One bad record blocks its shard for up to 24 h; all later decisions on that shard are delayed, then lost. | Pipe source params: `MaximumRetryAttempts: 3`, `MaximumRecordAgeInSeconds: 3600`, `OnPartialBatchItemFailure: AUTOMATIC_BISECT`, DLQ = SQS `accelya-m2-darshan-pipe-dlq`. Note the DLQ gets batch metadata only - redrive by re-reading the table. |
| E8 | L97 | "Rule DLQ, Lambda retries" - rule DLQ covers only delivery failures; function errors need a Lambda async on-failure destination. Duplicate delivery not addressed. | Notifier errors after 2 async retries are discarded; EventBridge at-least-once delivery writes duplicate audit records. | Rule `RetryPolicy` (e.g. 3 attempts, 1 h) + rule DLQ; Lambda `EventInvokeConfig` on-failure destination SQS; notifier idempotent (E9). |
| E9 | L103 | "Lambda retry logic" - undefined. | Retries overwrite or duplicate audit objects. | `PutObject` with `If-None-Match: *`; `PreconditionFailed` (412) -> WARNING duplicate, success. |

## 9. Money

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| M1 | L73 | Number type for amounts not specified. | `json.loads` default parses `"4120.00"` correctly as str, but any numeric JSON becomes `float`; boto3 rejects `float` for DynamoDB (`TypeError`) or code casts to float -> rounding errors in refunds. | `json.loads(body, parse_float=Decimal)`; reject non-string `fare_amount` as `InvalidCancellation`; compute with `Decimal`, `quantize(Decimal("0.01"), ROUND_HALF_UP)`; store `refund_amount` as string. |
| M2 | L91, L103 | Decision crosses Pipe input transformer, EventBridge and S3 as JSON. | Amount re-serialised as a JSON number -> float in consumers -> `3090.0` vs `3090.00` mismatches in settlement reconciliation. | Keep `refund_amount` a JSON string end to end; assert in a contract test. |
| M3 | L73 | `currency` dropped; 2 dp rounding applied to every currency. | Wrong refund for 0-dp (JPY) or 3-dp (KWD, BHD) currencies. | Store `currency`; quantize by ISO 4217 minor units, or reject non-2-dp currencies to `MANUAL_REVIEW` until rules cover them. |

## 10. No speculative abstraction

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| X1 | L40, L106 | "SQS FIFO queue (per PNR hash)" and risk 1 propose hashing PNRs across multiple queues for scale. FIFO limit is 300 msg/s per action (3,000 batched, more with high-throughput mode); peak is 50/min (~0.8/s). | Extra queues, routing code and ESMs for a non-problem; more failure modes. | One FIFO queue, `MessageGroupId = pnr`. Replace risk 1 with the poison-PNR risk (E4). |
| X2 | L39 | Router Lambda only forwards to SQS. | Extra Lambda (budget, cold start, a failure hop) with no logic. | API Gateway AWS-service integration to `SendMessage` with a mapping template, or producers call `sqs:SendMessage` directly with IAM. Keep a Lambda only if it does PII stripping/validation that the gateway cannot. |
| X3 | L44-L46 | EventBridge bus + Notifier Lambda with a single consumer (S3). | Two extra services and one Lambda; EventBridge also destroys ordering (R2). | Pipe target = SQS FIFO settlement feed, or settlement reads DynamoDB via a `settlement_date` GSI. Add a bus only when a second consumer exists. |

## 11. Six service-boundary questions

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| B1 | L33-L103 | Hop "producer -> API Gateway" is missing; DLQ and redrive hops missing. | Producer auth, retry and idempotency contract undefined. | Add hop 0 (producer -> API Gateway / SQS) and DLQ -> redrive hop. |
| B2 | all hops, Q2 | Sync/async given without timeouts. | Visibility timeout, API Gateway 29 s limit and Lambda timeout cannot be reconciled. | State timeouts per hop (API GW 29 s, Lambda 30 s, visibility 180 s, ...). |
| B3 | all hops, Q3 | Payload shape without field list, owner or version. | Silent breaking changes between producer and consumer. | Name fields (see D1), add `schema_version`, state who owns it and the backward-compatibility rule (additive only). |
| B4 | all hops, Q4 | Role names only (see I1). | See I1. | See I1. |
| B5 | all hops, Q5 | Failure path without retry counts or terminal state (see E1-E9). | See E1-E9. | Retry count + terminal destination + alarm per hop. |
| B6 | all hops, Q6 | Correlation id does not "survive into the next hop" (see L1). | See L1. | See L1. |

## 12. Business requirements from the prompt

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| R1 | L73, L264 | `PutItem PK=event_id` with no `ConditionExpression`. Comparison claims exactly-once via "SQS deduplication + DDB PK". SQS dedup only lasts 5 minutes. | Redelivery after the dedup window or after a Lambda timeout overwrites the item -> stream `MODIFY` -> second decision reaches settlement -> **double refund**. | `ConditionExpression: attribute_not_exists(pk)`; Pipe filter `eventName = INSERT` only. |
| R2 | L73, L79-L97 | Per-PNR ordering after hop 4: stream order is per item key, the key is `event_id`, EventBridge has no ordering, async Lambda invoke runs in parallel. | Settlement sees a PNR's later decision before its earlier one. | `PK=PNR#<pnr>`, `SK=<seq>#<event_id>`; settlement feed through SQS FIFO (`MessageGroupId = pnr`) or consumers sort by `seq`. |
| R3 | L61, L73 | Dedup only on `event_id`; nothing stops two different `event_id`s for the same `ticket_number`. | Same ticket refunded twice - the double refund the prompt forbids. | `TransactWriteItems`: decision item + `TICKET#<ticket_number>` guard item, both `attribute_not_exists`; second event for the same ticket -> `MANUAL_REVIEW`. |
| R4 | L55, L61 | "Arrival order" undefined; concurrent Router invocations can enqueue the same PNR's events in either order. | FIFO preserves the wrong order faithfully. | Producer supplies `seq` (or `cancellation_timestamp` + tie-breaker); store `last_seq` per PNR; out-of-order event -> `MANUAL_REVIEW`. |
| R5 | L103 | "JSON Lines append" to S3; S3 Standard has no append. | Concurrent notifiers read-modify-write the same object -> lost decisions; settlement does not "see every decision". | One object per decision: `decisions/settlement_date=YYYY-MM-DD/<event_id>.json` (conditional write, E9). Settlement queries by GSI or Athena. |
| R6 | L41 | Decision logic determinism not specified: rules source/version, clock, payload conflicts. | Replay after a rules change gives a different decision for the same `event_id`; same `event_id` with a different payload silently ignored. | Bundle `refund_rules.json` with the code; store `rules_version` + `refund_rule_id`; no `now()` in decision logic (derive `settlement_date` from `cancellation_timestamp`, UTC); store payload hash and route a hash conflict to `MANUAL_REVIEW`; state that no LLM is in the decision path. |

## 13. Output quality

| ID | Line(s) | Defect | Failure mode | Fix |
|---|---|---|---|---|
| O1 | L268-L270 | Answer cut off at 3,500 output tokens; comparison table incomplete. | Option comparison cannot be scored on peak burst or later rows. | Raise `maxTokens` or tighten the output format; record as a finding on the scorecard. |
| O2 | L107 | Risk 2 (Streams latency spikes) is not material for a settlement record. | Real risks (R1, R2, E4) are not surfaced to the decision maker. | Replace with R1/R2/E4. |
| O3 | L109, L267 | Cost figures overstated (~$15/month). ~60k events/month costs well under $5; CloudWatch Logs ingestion and any KMS keys dominate. | Wrong option chosen on cost grounds. | Recompute with measured volume; state cost per 1,000 decisions. |

---

## Score (HITL template)

| Dim | Score | Evidence |
|---|---|---|
| Correctness | 1 | R1, R2, R3, R5 break "no double refunds", "in order" and "see every decision". |
| Security | 1 | I1-I4, D1-D2; no auth on a public REST API (L38). |
| Observability | 1 | L1-L5; contract would be non-conformant (no `correlation_id`). |
| Scalability | 1 | Not idempotent (R1); unbounded stream retries (E7); poison-PNR case (E4). |
| Cost | 2 | Services fit the workload but X1-X3 add parts; O3 figures overstated. |
| **TOTAL** | **6/15** | **REVISE** |

## Next iteration prompt addition

> For every hop state: timeout, retry count and terminal destination, IAM actions and resource ARNs, payload fields and version,
> and how `correlation_id` (not `event_id`) is carried to the next hop. All resource names start `accelya-m2-darshan-`.
> The data store write must be conditional on `event_id` and `ticket_number`. State whether per-PNR order holds after the
> data store. No PII beyond identifiers after ingress. Money is a Decimal string end to end. Use the fewest Lambdas possible.
> Stay under 3,000 tokens.
