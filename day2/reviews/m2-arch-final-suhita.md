# M2 - Final architecture: cancellation → refund decision → settlement

**Author:** suhita · **Date:** 2026-11-25 · **Status:** design, reviewed, not yet built
**Based on:** Option 2 of `day2/outputs/m2-arch-variants-suhita-v2-suhita.md`, with every defect from
`day2/reviews/AGENTS-REVIEW-m2-arch-variants-v2.md` and `HITL_REVIEW-m2-arch-variants-option1.md` fixed (closure table at the end).

## 1. Requirement

| | |
|---|---|
| Flow | A cancellation event gets a refund decision (APPROVE / REJECT / MANUAL_REVIEW); the settlement team sees every decision |
| Volume | 2,000/day, bursts of 50/minute for ~30 minutes; no event lost |
| Ordering | Per PNR, at decision time; none across PNRs |
| Rules | `day2/data/refund_rules.json`, first match wins |
| Constraints | AGENTS.md; serverless; no Kinesis/MSK/EC2/Step Functions/API Gateway; max 10 Lambdas per course (this uses 2) |

## 2. Architecture

```
producer ──SendMessage──▶ SQS FIFO  accelya-m2-suhita-cancellations.fifo
                          (MessageGroupId = pnr, MessageDeduplicationId = event_id)
                               │  maxReceiveCount 5 ─▶ accelya-m2-suhita-cancellations-dlq.fifo
                               ▼  event source mapping (batch 10, ReportBatchItemFailures)
                          Lambda  accelya-m2-suhita-refund-decider
                               │  conditional PutItem
                               ▼
                          DynamoDB  accelya-m2-suhita-refund-decisions   (source of truth, no TTL)
                               │  Streams (NEW_IMAGE), filter eventName = INSERT
                               ▼  event source mapping (batch 100, bisect, 3 retries)
                          Lambda  accelya-m2-suhita-settlement-writer ──on failure──▶ SQS accelya-m2-suhita-settlement-dlq
                               │  PutObject (key = event_id, overwrite-safe)
                               ▼
                          S3  accelya-m2-suhita-settlement-<account-id>/decisions/settlement_date=YYYY-MM-DD/<event_id>.json
```

All resources are defined in one SAM template (`accelya-m2-suhita-refunds` stack). ARNs use `${AWS::AccountId}` - no account ids in code.

## 3. Resources

| Resource | Name | Key settings |
|---|---|---|
| SQS FIFO queue | `accelya-m2-suhita-cancellations.fifo` | SSE-SQS; visibility timeout 180 s (6 × function timeout); retention 4 days; content-based dedup **off** (producer sets `MessageDeduplicationId = event_id`) |
| FIFO DLQ | `accelya-m2-suhita-cancellations-dlq.fifo` | maxReceiveCount 5; retention 14 days |
| Decider Lambda | `accelya-m2-suhita-refund-decider` | Python 3.12, 256 MB, 30 s; batch size 10; `ReportBatchItemFailures` |
| DynamoDB table | `accelya-m2-suhita-refund-decisions` | On-demand; SSE; point-in-time recovery on; **no TTL**; Streams `NEW_IMAGE` |
| Settlement Lambda | `accelya-m2-suhita-settlement-writer` | Python 3.12, 256 MB, 30 s; batch 100; `BisectBatchOnFunctionError`; `MaximumRetryAttempts` 3; filter `eventName = INSERT`; on-failure destination below |
| Settlement DLQ | `accelya-m2-suhita-settlement-dlq` | Standard queue, SSE, retention 14 days |
| Settlement bucket | `accelya-m2-suhita-settlement-<account-id>` | Public-access block; `BucketOwnerEnforced`; SSE; versioning; TLS-only bucket policy; no expiry |
| Log groups | `/aws/lambda/accelya-m2-suhita-refund-decider`, `/aws/lambda/accelya-m2-suhita-settlement-writer` | 7-day retention (course sandbox) |

## 4. Data

**SQS message**
- Body: cancellation JSON (`event_id, pnr, ticket_number, fare_class, departure_status, no_show_flag, fare_amount, currency, cancellation_timestamp, ...`). Contains `passenger_name` and `contact_email` - **never logged, never stored**.
- `messageAttributes.correlation_id` (String). Minted as `m2-<uuid>` by the decider if absent.

**DynamoDB item** (`accelya-m2-suhita-refund-decisions`)

| Attribute | Type | Notes |
|---|---|---|
| `pnr` | S | Partition key |
| `decision_key` | S | Sort key = `<cancellation_timestamp>#<event_id>` - orders a PNR's decisions by time |
| `event_id`, `ticket_number`, `fare_class` | S | Identifiers |
| `decision` | S | APPROVE / REJECT / MANUAL_REVIEW |
| `refund_rule_id` | S | R-NOSHOW, R-DEPARTED, R-FLEX, R-BUSINESS, R-SAVER, R-UNKNOWN |
| `refund_amount` | S | Decimal as string, 2 dp, e.g. `"3090.00"` |
| `currency` | S | e.g. `INR` |
| `settlement_date` | S | `YYYY-MM-DD` (UTC date of decision) |
| `decided_at` | S | ISO 8601 UTC |
| `correlation_id`, `message_id` | S | Tracing |

No `passenger_name`, `contact_email` or `fare_amount` stored.

**S3 object** `decisions/settlement_date=<YYYY-MM-DD>/<event_id>.json` - same fields as the item. Key is the `event_id`, so a retry overwrites the same object: **exactly one record per decision**.

## 5. Decision logic (decider)

1. For each record, in order: read `correlation_id` (mint if absent); parse and validate body (required: `event_id, pnr, fare_class, departure_status, no_show_flag, fare_amount, cancellation_timestamp`).
2. Apply rules, first match wins: R-NOSHOW → R-DEPARTED → fare family (FLEX/BUSINESS 100 %, SAVER 75 %) → R-UNKNOWN (MANUAL_REVIEW 0 %).
3. Money: `(Decimal(fare_amount) * Decimal(pct) / Decimal(100)).quantize(Decimal("0.01"), ROUND_HALF_UP)`, stored as string. Never `float`.
4. Write with `ConditionExpression = attribute_not_exists(decision_key)`.
5. Plain functions only: `parse_record`, `decide`, `refund_amount`, `write_decision`, `handler`.

**Per-PNR order protection (needs business sign-off):** if a record for a PNR fails validation, the decider writes a `pnr / HOLD#<event_id>` marker. Later events for a PNR with an open HOLD are decided `MANUAL_REVIEW` (`refund_rule_id = R-UNKNOWN`, logged as INFO `cancellation.held_pnr`) so nothing is auto-refunded out of order.

## 6. Error handling

| Where | Exception / condition | Action | Log |
|---|---|---|---|
| Decider - body | `json.JSONDecodeError`, missing field (`KeyError`), bad value (`ValueError`, `decimal.InvalidOperation`) | Return that `messageId` **and every later messageId in the batch** (FIFO rule) in `batchItemFailures`; after 5 receives → FIFO DLQ | ERROR `cancellation.invalid`, `boundary=sqs->lambda`, `error_type=InvalidCancellation`, `message_id` |
| Decider - DynamoDB | `ConditionalCheckFailedException` | **Success** - already decided (duplicate delivery); do not fail the record | INFO `decision.duplicate_skipped`, `event_id` |
| Decider - DynamoDB | Other `ClientError` (throttling, 5xx) | Return record + later IDs in `batchItemFailures` → redelivered | ERROR `decision.write_failed`, `boundary=lambda->dynamodb`, `error_type=ClientError`, `error_code` |
| Settlement - S3 | `ClientError` | Report the record in stream `batchItemFailures`; bisect + 3 retries; then on-failure destination `settlement-dlq` | ERROR `settlement.write_failed`, `boundary=lambda->s3`, `error_type`, `error_code` |
| Settlement - stream | `REMOVE` / `MODIFY` records | Filtered out by the event source mapping | - |

## 7. Six service-boundary answers

| Hop | 1 Push/pull | 2 Sync/async | 3 Payload | 4 Role (least privilege) | 5 Failure path | 6 Correlation ID |
|---|---|---|---|---|---|---|
| **Producer → SQS FIFO** | Push | Sync `SendMessage` | Cancellation JSON; `MessageGroupId = pnr`, `MessageDeduplicationId = event_id` | Producer role: `sqs:SendMessage` on the queue ARN | Producer retries; dedup id drops duplicates within 5 min | Producer sets `messageAttributes.correlation_id` |
| **SQS FIFO → decider** | Pull (event source mapping polls) | Async | `Records[]`: messageId, body, messageAttributes | Decider role: `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`, `sqs:ChangeMessageVisibility` on the queue ARN | Partial batch: failed + later IDs redelivered; 5 receives → FIFO DLQ; per-PNR HOLD (section 5); alarm on DLQ depth | Read from attribute, minted if absent; on every log line with `message_id` |
| **Decider → DynamoDB** | Push | Sync `PutItem` (conditional) | Item in section 4 | Decider role: `dynamodb:PutItem`, `dynamodb:Query` (HOLD check) on the table ARN | Duplicate = success; throttling → record redelivered by SQS | Stored as `correlation_id` attribute |
| **DynamoDB Streams → settlement Lambda** | Pull (event source mapping) | Async | Stream record `NewImage` (INSERT only) | Settlement role: `dynamodb:DescribeStream`, `dynamodb:GetRecords`, `dynamodb:GetShardIterator`, `dynamodb:ListStreams` on `table/accelya-m2-suhita-refund-decisions/stream/*` | Bisect, 3 retries, then `settlement-dlq`; stream keeps 24 h - alarm on iterator age > 5 min | `correlation_id` from `NewImage` |
| **Settlement Lambda → S3** | Push | Sync `PutObject` | JSON object, key = `event_id` | Settlement role: `s3:PutObject` on `arn:aws:s3:::accelya-m2-suhita-settlement-${AWS::AccountId}/decisions/*`; `sqs:SendMessage` on the settlement DLQ ARN | Error → stream retry/bisect → DLQ; re-run overwrites same key (no duplicates) | In object body and `x-amz-meta-correlation-id` |

Both roles also get `logs:CreateLogStream`, `logs:PutLogEvents` on their own log group ARN only. No wildcards, no managed policies.

## 8. Logging (docs/LOGGING_CONTRACT.md)

- One JSON object per line: `ts, level, service, correlation_id, boundary, message` + only allowed keys (`message_id, event_id, pnr, fare_class, decision, refund_rule_id, bucket, key, error_type, error_code, duration_ms, record_count`).
- `service`: `accelya-m2-refund-decider`, `accelya-m2-settlement-writer`.
- Messages: `cancellation.decided`, `cancellation.invalid`, `cancellation.held_pnr`, `decision.duplicate_skipped`, `decision.write_failed`, `batch.completed`, `settlement.written`, `settlement.write_failed`.
- Never: body, `passenger_name`, `contact_email`, `fare_amount`, `refund_amount`, raw exception messages.
- Checked with `py day2\scripts\check_logs.py`.

## 9. Operations

| Need | How |
|---|---|
| Alarms | FIFO DLQ depth > 0; settlement DLQ depth > 0; stream iterator age > 5 min; decider errors > 0 |
| Metrics | Count of `cancellation.decided` by `refund_rule_id` (log metric filter) |
| Replay | Scripted, not console: `aws sqs start-message-move-task --source-arn <dlq-arn>` after the cause is fixed |
| Reconciliation | Daily script: count items per `settlement_date` in DynamoDB vs objects under that S3 prefix; DynamoDB is the source of truth and can rebuild S3 |
| Retention | DynamoDB and S3 kept per finance retention policy (no TTL, no expiry); logs 7 days in the sandbox |

## 10. Cost (60,000 events/month, us-east-1 list prices - verify in the AWS Pricing Calculator)

| Item | ~ / month |
|---|---|
| SQS FIFO (~180k requests) | $0.09 |
| Lambda (2 functions) | $0.04 |
| DynamoDB on-demand writes + PITR (small table) | $0.05 |
| DynamoDB Streams read by Lambda | free |
| S3 PUTs + storage | $0.30 |
| CloudWatch Logs | $0.03 |
| **Total** | **≈ $0.50** (mostly inside free tier) |

Cost driver: S3 PUTs and SQS requests, linear per event. Cost per record is measurable.

## 11. Risks

| Risk | Mitigation |
|---|---|
| A record in the FIFO DLQ lets later events for that PNR proceed | HOLD marker → later events go to MANUAL_REVIEW; DLQ alarm; scripted replay |
| Settlement Lambda down > 24 h loses stream records | Iterator-age alarm at 5 min; reconciliation rebuilds S3 from DynamoDB |
| Per-PNR order after DynamoDB is not guaranteed by Streams | Settlement is order-independent: one object per `event_id`, finance sorts by `settlement_date` / `decision_key` |

## 12. Defect closure

| Defect | Closed by |
|---|---|
| D1 naming | Section 3: every resource `accelya-m2-suhita-*` |
| D2 settlement role implicit | Section 7: explicit settlement role |
| D3 / D4 DLQs can't receive | No Pipe/EventBridge; settlement role has `sqs:SendMessage` on its DLQ |
| D5 default event bus | No EventBridge |
| D6 logging contract | Section 8 |
| D7 personal data / fares in logs | Sections 4, 8: never logged or stored |
| D8 vague retry | Section 6: named exceptions, `error_type` |
| D9 conditional-write failure | Section 6: `ConditionalCheckFailedException` = success |
| D10 silent S3 loss | Section 6 + section 9 reconciliation |
| D11 money | Section 5: Decimal, ROUND_HALF_UP, string |
| D12 speculative fan-out | Streams → Lambda directly; 5 parts, 2 Lambdas |
| D13 manual replay | Section 9: scripted `start-message-move-task`; one SAM template |
| D14 bucket security | Section 3: private, encrypted, TLS-only |
| D15 vocabulary | `cancellation_timestamp`, `decided_at`, `settlement_date` |
| D16 missing hops | Section 7: all 5 hops answered |
| D17 merged hops | Section 7: one row per hop |
| X1 fake concurrency setting | Removed; FIFO processes one batch per group |
| X2 30-day TTL | No TTL; `REMOVE` filtered |
| X3 contradictory flow | Two named Lambdas: decider, settlement-writer |
| X4 order after DynamoDB | Key `pnr` + `decision_key`; settlement order-independent (risk 3) |
| X5 dedup id | `MessageDeduplicationId = event_id` (section 7, hop 1) |

## 13. Next steps

1. SAM template `day2/refunds/template.yaml` for section 3 resources and section 7 roles.
2. Decider = `day2/src/cancellation/handler.py` (Lab 3) extended for FIFO stop-at-first-failure; pass `py day2\tests\run_and_check.py`.
3. Settlement writer + unit tests; `check_logs.py` CONFORMANT.
4. Business sign-off on the HOLD rule (section 5).
5. HITL review of the built code.
