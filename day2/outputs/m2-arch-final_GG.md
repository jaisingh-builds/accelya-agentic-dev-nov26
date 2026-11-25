# M2 final architecture — ticket cancellation refunds (Option 1, hardened)

**Author:** GG · **Date:** 2026-11-25 · **Module:** M2 · **Region:** us-east-1 · **Status:** for HITL review
**Based on:** Option 1 of `m2-arch-options-trainer.md` (SQS FIFO), with the fixes from the review applied.
**Requirements:** 2,000 cancellations/day (~60K/month), peaks of 100/minute; ordering per PNR (a re-booking
must not overtake its cancellation); one decision per cancellation (APPROVE / REJECT / MANUAL_REVIEW); settlement
sees every decision; no auto-reject when no rule matches; no Kinesis / MSK / EC2; never log names, emails or amounts.

---

## 1. One-line summary
An SQS FIFO queue grouped by PNR feeds one decision Lambda. The Lambda saves the decision and locks the original
ticket's coupon in a single DynamoDB transaction. DynamoDB Streams then delivers every decision to settlement, and
manual-review cases to a review queue, through EventBridge Pipes, with no extra Lambda and no dual write.

```
 producer ──SendMessage──▶ SQS FIFO (group = pnr) ──poll──▶ Lambda: refund-decider
                              │ DLQ (FIFO)                    │ 1 GetItem   ─▶ DynamoDB issued-tickets
                                                              │ 2 TransactWrite (decision + coupon lock)
                                                              ▼
                                                    DynamoDB refund-decisions ── Streams (NEW_IMAGE)
                                                              ├─ Pipe: all decisions ─────▶ SQS FIFO settlement
                                                              └─ Pipe: MANUAL_REVIEW only ─▶ SQS manual-review
```

## 2. Services (all names `accelya-m2-<learner>-…`, declared in `day2/template.yaml`)
| # | Resource | Name | Key settings |
|---|---|---|---|
| 1 | SQS FIFO | `…-cancellation.fifo` | `MessageGroupId = pnr`, dedup ID = `event_id`, SSE-KMS, visibility 180 s, redrive to `…-cancellation-dlq.fifo` after 5 receives |
| 2 | Lambda | `…-refund-decider` | Python 3.12, 256 MB, 30 s timeout, batch 10, `ReportBatchItemFailures`, reserved concurrency 5 |
| 3 | DynamoDB | `…-issued-tickets` | PK `ticket_number`; original `fare_amount`, `tax_amount`, `currency`, `utilisation_date`, `coupon_status`, `pnr` |
| 4 | DynamoDB | `…-refund-decisions` | PK `ticket_number`; Streams `NEW_IMAGE`; PITR on; **no TTL** (settlement / audit record) |
| 5 | EventBridge Pipe | `…-settlement-pipe` | source: decisions stream; target: settlement queue; source DLQ; retries 3 |
| 6 | SQS FIFO | `…-settlement.fifo` | `MessageGroupId = pnr`, dedup ID = `event_id`; settlement team's feed |
| 7 | EventBridge Pipe | `…-review-pipe` | filter `decision = MANUAL_REVIEW`; target: review queue |
| 8 | SQS | `…-manual-review` | human approval work queue; DLQ + age-of-oldest-message alarm |
| 9 | KMS key | `…-refunds-key` | one customer-managed key for the queues, tables and logs |

**Lambda count: 1** (course limit is 10). Pipes replace the publisher and review Lambdas.

## 3. Refund rules (from the ORIGINAL ticket, never the event's amounts)
First match wins. Money is `Decimal`, `ROUND_HALF_UP`, 2 dp, returned as strings.

| Order | Rule | When | Decision | Fare refunded | Taxes |
|---|---|---|---|---|---|
| 1 | R-NOSHOW | `no_show_flag` true | REJECT | 0 % | 0 % |
| 2 | R-DEPARTED | `departure_status == departed` | REJECT | 0 % | 0 % |
| 3 | R-USED | `coupon_status` USED or REFUNDED | REJECT | 0 % | 0 % |
| 4 | R-SAMEDAY* | cancellation date == `utilisation_date` | APPROVE | 0 % | 100 % |
| 5 | R-LATE* | `utilisation_date` − cancellation date < 2 days | APPROVE | 50 % | 100 % |
| 6 | R-FLEX / R-BUSINESS | fare class Y B M / J C D | APPROVE | 100 % | 100 % |
| 7 | R-SAVER | fare class K L Q V | APPROVE | 75 % | 100 % |
| 8 | R-UNKNOWN | anything else | **MANUAL_REVIEW** (never auto-reject) | 0 % | 0 % |

Caps: refunded fare ≤ original `fare_amount`; total ≤ `fare_amount + tax_amount`.
\* Rules 4–5 and the tax column are **refund_rules v1.1, pending business sign-off**. Today's handler and
harness implement v1.0 (rules 1, 2, 6, 7, 8 on fare only).

## 4. Six service-boundary questions, every hop

### Hop 1 — producer → SQS FIFO
| Q | Answer |
|---|---|
| Push/pull | Push: producer calls `SendMessage`. |
| Sync/async | Sync API call (SDK timeout 5 s, 3 SDK retries); processing downstream is async. |
| Payload | Cancellation JSON v1: `event_id, event_type, pnr, ticket_number, airline_code, fare_class, departure_status, no_show_flag, cancellation_date`. Re-booking events use the **same queue and the same `MessageGroupId = pnr`**, so a re-booking can't overtake its cancellation. The producer owns the schema; new fields are optional only. |
| Role | Producer role: `sqs:SendMessage` on the queue ARN, `kms:GenerateDataKey` on the key ARN. Queue policy also denies any other principal (`aws:PrincipalArn`). |
| Failure | SDK error → producer retries with the **same** dedup ID (`event_id`), so a retry inside 5 min is dropped as a duplicate. |
| Corr. ID | Message attribute `correlation_id` set by the producer. |

### Hop 2 — SQS FIFO → Lambda (event source mapping)
| Q | Answer |
|---|---|
| Push/pull | Pull: the Lambda poller reads batches of up to 10. |
| Sync/async | Poller waits for the handler (sync), 30 s function timeout; visibility timeout 180 s (6×). |
| Payload | SQS records `messageId`, `body`, `messageAttributes`. Body is validated; `passenger_name` / `contact_email` are dropped at once and never stored, forwarded or logged. |
| Role | Function role: `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on the queue ARN; `kms:Decrypt` on the key ARN. |
| Failure | **FIFO rule:** on the first failed record, return it **and every later `messageId` in the batch** in `batchItemFailures`, then stop. Invalid body → one ERROR line, same treatment. After 5 receives → FIFO DLQ + alarm; ops replays it with the runbook before releasing later events for that PNR. |
| Corr. ID | Read from `messageAttributes.correlation_id`; minted `m2-<uuid>` if absent (WARNING `correlation_id.minted`). |

### Hop 3 — Lambda → DynamoDB `issued-tickets` (read)
| Q | Answer |
|---|---|
| Push/pull | Pull: `GetItem` by `ticket_number`, strongly consistent. |
| Sync/async | Sync, 1 s timeout, SDK retries 2. |
| Payload | Original `fare_amount`, `tax_amount`, `currency`, `utilisation_date`, `coupon_status`, `pnr`. `pnr` must match the event, or the decision is MANUAL_REVIEW (`reason_code = pnr_mismatch`). |
| Role | `dynamodb:GetItem` on the issued-tickets table ARN; `kms:Decrypt`. |
| Failure | Not found → MANUAL_REVIEW (`ticket_not_found`). Throttling / `ClientError` → record fails (hop 2 rule) and is retried. |
| Corr. ID | Not sent to DynamoDB; on every log line for the read (`boundary = lambda->dynamodb`). |

### Hop 4 — Lambda → DynamoDB (decision + coupon lock, one transaction)
| Q | Answer |
|---|---|
| Push/pull | Push: `TransactWriteItems`. |
| Sync/async | Sync, 2 s timeout, SDK retries 2. |
| Payload | (a) `Put` decision `{ticket_number, event_id, pnr, airline_code, fare_class, decision, refund_rule_id, refund_fare_amount, refund_tax_amount, refund_total, currency, correlation_id, decided_at}` with `attribute_not_exists(ticket_number)`. (b) **APPROVE and MANUAL_REVIEW only:** `Update` issued ticket `coupon_status = REFUND_PENDING` / `UNDER_REVIEW` with condition `coupon_status = OPEN`. REJECT and "ticket not found" write (a) alone, because their coupon is not OPEN or doesn't exist. |
| Role | `dynamodb:PutItem` on the decisions table ARN, `dynamodb:UpdateItem` on the issued-tickets ARN (both via `TransactWriteItems`); `kms:Encrypt`, `kms:GenerateDataKey`. |
| Failure | `TransactionCanceledException`: read `CancellationReasons`. **(a) failed** → already decided → read the stored decision, log INFO `cancellation.duplicate`, treat the record as **success** (no retry loop, no second refund). **Only (b) failed** → the coupon changed since hop 3 → record fails (hop 2 rule) and is re-decided on retry, when R-USED applies. Any other `ClientError` → record fails. |
| Corr. ID | Stored on the decision item, so the stream carries it onward. |

### Hop 5 — decisions stream → Pipe → settlement queue
| Q | Answer |
|---|---|
| Push/pull | Pull: the Pipe polls DynamoDB Streams. |
| Sync/async | Async to the Lambda; the Pipe delivers each record in order per shard (per `ticket_number`). |
| Payload | Input transformer → settlement message v1 `{event_id, ticket_number, pnr, decision, refund_rule_id, refund_fare_amount, refund_tax_amount, refund_total, currency, correlation_id}`. `MessageGroupId = pnr`, dedup ID = `event_id`. |
| Role | Pipe role: `dynamodb:DescribeStream`, `GetRecords`, `GetShardIterator`, `ListStreams` on the stream ARN; `sqs:SendMessage` on the settlement queue ARN; KMS decrypt/encrypt on the key. |
| Failure | Pipe retries 3, then the record goes to the Pipe's source DLQ (SQS) + alarm. Stream retention is 24 h, so the DLQ alarm is paged. The decision is already safe in DynamoDB and can be replayed from there. |
| Corr. ID | Copied from the item into the message **body** (Pipes' SQS target can't set message attributes). |

### Hop 6 — decisions stream → Pipe → manual-review queue
Same as hop 5, with a Pipe filter `{"dynamodb":{"NewImage":{"decision":{"S":["MANUAL_REVIEW"]}}}}` and target
`…-manual-review`. Reviewers approve or reject through a separate, authenticated tool (out of scope for M2).
Their outcome is written back as a new decision version.

## 5. Security
- **IAM:** one role per principal; named actions on the ARNs above only. No `*` actions or resources.
  ESM and Pipes use roles (no resource policies to scope).
- **Encryption:** one customer-managed KMS key for both queues, both tables, the DLQs and the log groups.
  TLS is enforced by queue policy (`aws:SecureTransport`).
- **Entry point:** no public API. Only the producer role may send (queue policy with `aws:PrincipalArn`).
- **PII:** `passenger_name` and `contact_email` are dropped in the Lambda before anything is stored. The decision
  item and the messages carry identifiers and amounts only.
- **Data protection:** PITR and deletion protection on both tables; no TTL on decisions.
- **Secrets:** none needed (no database credentials, no API keys).

## 6. Logging (docs/LOGGING_CONTRACT.md v1.1)
- One JSON object per line: `ts, level, service = accelya-m2-cancellation, correlation_id, boundary, message`,
  plus `message_id, event_id, pnr, ticket_number, fare_class, refund_rule_id, decision` where relevant.
- `boundary` values: `sqs->lambda`, `lambda->dynamodb`, `internal`. **Not** `dynamo` or `s3`, which fail the
  contract pattern.
- ERROR lines carry `error_type` (and `error_code`). Never logged: body, names, emails, `fare_amount`,
  refund amounts, raw exception messages.
- Log groups: KMS-encrypted, 30-day retention.
- **Alarms:**
  - cancellation DLQ depth > 0
  - Pipe DLQ depth > 0
  - manual-review oldest message > 4 h
  - Lambda errors > 0

## 7. Cost (60,000 cancellations/month, us-east-1 list prices, before free tier)
| Item | Quantity | Unit price | Monthly |
|---|---|---|---|
| SQS FIFO (send + receive + delete, intake and settlement) | ~360K requests | $0.50 / M | $0.18 |
| SQS standard (manual review, ~5 %) | ~9K requests | $0.40 / M | <$0.01 |
| Lambda requests + compute (256 MB, ~200 ms) | 60K, 3,000 GB-s | $0.20 / M, $0.0000166667 / GB-s | $0.06 |
| DynamoDB writes (transaction = 2 items × 2) | ~240K WRU | $0.625 / M | $0.15 |
| DynamoDB reads (strong `GetItem`) | ~60K RRU | $0.125 / M | $0.01 |
| DynamoDB Streams reads (2 Pipes) | ~120K | $0.02 / 100K | $0.02 |
| EventBridge Pipes | ~63K events | $0.40 / M | $0.03 |
| KMS customer-managed key + requests | 1 key, ~200K requests | $1 / key, $0.03 / 10K | $1.60 |
| CloudWatch Logs (~90 MB) + 4 alarms | | $0.50 / GB, $0.10 / alarm | $0.45 |
| **Total** | | | **≈ $2.50 / month** |

About 80 % is fixed (KMS key and alarms); the per-cancellation cost is about $0.0001. Using AWS-managed keys
instead of a customer-managed key would save ~$1/month but loses key policy control. Recommendation: keep the CMK.

## 8. Risks and mitigations
1. **A stuck message holds up a PNR.** With FIFO, one failing record stops later events for that PNR. After 5
   receives it goes to the DLQ and the group continues, so ordering for that PNR depends on the replay runbook
   and the DLQ alarm.
2. **Stream retention is 24 h.** If both Pipe delivery and its DLQ fail for 24 h, settlement messages are lost.
   The decisions table is the source of truth; a daily reconciliation compares decisions with settlement receipts.
3. **Rules v1.1 not yet signed off.** R-SAMEDAY, R-LATE and tax refunds change amounts; ship behind a
   rules version flag once the business confirms.

## 9. What changed from the colleague's Option 1
| Colleague's Option 1 | Final |
|---|---|
| Reuses `handler.py` as-is (continues after a failure) | FIFO stop-at-first-failure in hop 2 |
| Duplicate check on `event_id`; a duplicate is a failure (loops to DLQ) | Key `ticket_number`; a duplicate is success, returning the stored decision |
| Two events for one ticket = two refunds | `TransactWriteItems` with coupon lock `coupon_status = OPEN` |
| DynamoDB put, then SNS publish (dual write) | Streams + Pipes deliver every saved decision (outbox) |
| Producer sets no dedup ID | `MessageDeduplicationId = event_id` |
| S3 + optional Lambda for manual review | Filtered Pipe → review queue, 0 Lambdas |
| `boundary = dynamo / s3` | Contract values `lambda->dynamodb`, `sqs->lambda` |
| TTL on decisions | No TTL; PITR + deletion protection |
| Only S3 encrypted | One CMK for everything; TLS enforced |
| 2 Lambdas, ~$0.40/month | 1 Lambda, ~$2.50/month (KMS and alarms are most of it) |

## 10. Handler changes needed (`day2/src/cancellation/handler.py`)
1. FIFO mode: on the first failure, add that and every later `messageId` to `batchItemFailures` and stop.
2. Read the original ticket (hop 3) and compute from its amounts; drop the event's `fare_amount`.
3. `TransactWriteItems` (hop 4); coupon update only for APPROVE / MANUAL_REVIEW; use `CancellationReasons`
   to tell "already decided" (success) apart from "coupon changed" (retry).
4. Add rules R-USED, R-SAMEDAY, R-LATE and tax refunds behind a rules-version flag (v1.1).
5. Extend the harness fixtures for: duplicate event, second cancellation of the same ticket, a ticket that
   isn't found, a PNR mismatch, and a FIFO failure in the middle of a batch.

## 11. Open decisions for the business
- Confirm rules v1.1 (R-SAMEDAY, R-LATE, tax refunds) and the meaning of `utilisation_date`.
- The manual-review tool and who approves, plus the SLA behind the 4-hour alarm.
- What settlement consumes: the FIFO queue as designed, or a daily file built from the decisions table.
