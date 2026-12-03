# AGENTS.md review — m2-arch-variants v2 (Options 1 and 2)

**Artefact:** `day2/outputs/m2-arch-variants-suhita-v2-suhita.md` (line numbers below refer to this file)
**Rules:** `AGENTS.md` (rule line numbers in brackets, e.g. AG-19)
**Reviewer:** suhita · **Date:** 2026-11-25
**Scope note:** Option 2 is truncated at line 140; its missing hops are listed as gaps (D16).

## Defects

| # | Rule | Line(s) | Option | Defect | Failure mode | Fix |
|---|---|---|---|---|---|---|
| D1 | AG-18 resource names start `accelya-m<module>-<learner>-` | 57, 58, 68, 80, 90, 101, 128, 129, 139 | 1, 2 | Names `cancellation-fifo.fifo`, `cancellation-dlq.fifo`, `RefundDecisions`, `settlement-pipe-dlq`, `settlement-writer`, `settlement-records` | Collide with other learners in a shared account; deploy fails on "already exists"; cleanup scripts that match `accelya-m2-<learner>-` miss them | `accelya-m2-suhita-cancellations.fifo`, `accelya-m2-suhita-cancellations-dlq.fifo`, `accelya-m2-suhita-refund-decisions`, `accelya-m2-suhita-settlement-writer`, bucket `accelya-m2-suhita-settlement-<account-id>` |
| D2 | AG-19 IAM: named actions on ARN-scoped resources | 90 | 1 | Settlement Lambda's role is "implicit" — no actions, no resources | Role gets created by hand or with a broad managed policy; reviewer can't verify least privilege | Explicit role: `s3:PutObject` on `arn:aws:s3:::accelya-m2-suhita-settlement-<acct>/decisions/*`, logs on its own log group only |
| D3 | AG-19 | 79–80 | 1 | Pipe role has no `sqs:SendMessage` on its DLQ `settlement-pipe-dlq` | Pipe can't deliver failures to the DLQ → failed decisions are dropped silently | Add `sqs:SendMessage` on the DLQ's ARN to the Pipe role |
| D4 | AG-19 | 91 | 1 | Rule-target DLQ `settlement-lambda-dlq` has no queue policy allowing EventBridge to send | Same: failed invocations are lost instead of parked | Queue policy: allow `events.amazonaws.com` `sqs:SendMessage`, condition `aws:SourceArn` = the rule ARN |
| D5 | AG-19 | 79 | 1 | `events:PutEvents` on the **default** bus | Decision events mix with AWS service events; any rule on the default bus can read them | Custom bus `accelya-m2-suhita-refunds`, scope `events:PutEvents` to its ARN |
| D6 | AG-21/22 logging contract: required keys on every line | 59, 92, 130 | 1, 2 | "Log on every line" / "logged" without the contract keys; Option 2 (130) doesn't say it logs the correlation_id at all | Logs fail `check_logs.py`; a decision can't be traced queue → table → S3 | State the shape: `ts, level, service=accelya-m2-<name>, correlation_id, boundary, message` + `message_id`, `event_id`, `refund_rule_id` only |
| D7 | AG-23 never log payloads, passenger names, emails, fare amounts | 56, 127 | 1, 2 | Message body (contains `passenger_name`, `contact_email`, `fare_amount`) flows through with no statement that it's never logged | A `print(event)` or error log leaks personal data and fares into CloudWatch | Add: "log identifiers and counts only; never the body, passenger_name, contact_email, fare_amount"; on parse errors log `error_type`, not the body |
| D8 | AG-24 explicit error paths with `boundary` and `error_type` | 69 | 1 | "Lambda retries 2x… message returns to queue" — no named exception, no ERROR log | Throttling and validation errors look identical; a bad record retries until the DLQ and blocks its PNR | Catch `ClientError` (throttling → retry/return in batchItemFailures), `ValueError`/`KeyError` (bad body → ERROR `InvalidCancellation`, return in batchItemFailures) |
| D9 | AG-24 | 136, 140 | 2 | Conditional write `attribute_not_exists(event_id)` but `ConditionalCheckFailedException` not handled (failure path truncated) | A redelivered duplicate raises, retries 3x, lands in the DLQ and breaks that PNR's order | Catch `ConditionalCheckFailedException` → treat as success, log INFO `decision.duplicate_skipped`, do not return it as a failure |
| D10 | AG-24 | 102 | 1 | "Event lost from S3 but remains in DynamoDB" — accepted, no ERROR log, no alarm | Settlement silently incomplete; nobody notices until finance reconciles | Log ERROR `boundary=lambda->s3`, `error_type`; on-failure destination; daily reconciliation count DynamoDB vs S3 |
| D11 | AG-25 money is Decimal, ROUND_HALF_UP | 67, 78, 100, 138 | 1, 2 | `refund_amount` type and rounding unspecified | Float math gives 3089.9999…; boto3 rejects `float` for DynamoDB (TypeError) → write fails; JSON can't serialise `Decimal` | Compute `Decimal(fare_amount) * pct / 100`, `quantize(Decimal("0.01"), ROUND_HALF_UP)`; store and send as string `"3090.00"` |
| D12 | AG-26 no speculative abstraction | 76–79, 83–92 | 1 | Streams → Pipe → EventBridge → rule → Lambda for ONE consumer | Two extra services, two extra DLQs, two more places to lose a record, higher cost — for fan-out nobody asked for | Streams → settlement Lambda directly (as Option 2); add EventBridge only when a second consumer exists |
| D13 | AG-12 infrastructure as code (SAM), no click-ops | 80, 91 | 1 | "Manual replay" from DLQs | Replay done in the console: unreviewed, unrepeatable, easy to replay out of order | Scripted replay (`aws sqs start-message-move-task` / redrive) documented in the repo; all resources in the SAM template |
| D14 | AG-14 no public S3 buckets (and repo norm: private + encrypted) | 101 | 1 | Settlement bucket's access and encryption not stated | Bucket created without public-access block or encryption; settlement data exposed | Public-access block, `BucketOwnerEnforced`, SSE, TLS-only bucket policy (as `day1/s3bucket/template.yaml`) |
| D15 | AG-6/7 airline vocabulary | 67, 100, 138 | 1, 2 | Generic `timestamp`; no `settlement_date` | Ambiguous which time it is; S3 can't be partitioned by settlement day for finance | `cancellation_timestamp`, `decided_at`, `settlement_date`; S3 key `decisions/settlement_date=YYYY-MM-DD/<event_id>.json` |
| D16 | AG-29 six questions for every hop | 140 → end | 2 | Hop 2 failure path cut off; hops 3 (Streams → Lambda) and 4 (Lambda → S3) missing | Settlement hop undesigned: no retry/bisect, no IAM, no S3 key — exactly-once not demonstrated | Answer all six questions for the missing hops; settlement S3 key = `event_id` |
| D17 | AG-29 | 72–81 | 1 | "DynamoDB → EventBridge" collapses three hops (table → stream → Pipe → bus) into one | Failure and IAM questions answered for the Pipe only; the stream retention (24 h) and bus permissions are skipped | Split into DynamoDB → Streams, Streams → Pipe, Pipe → EventBridge, each with six answers |

## Other defects (not AGENTS.md rules, but block the HITL review)

| # | Line(s) | Option | Defect | Failure mode | Fix |
|---|---|---|---|---|---|
| X1 | 54, 125 | 1, 2 | "max concurrency 2 per MessageGroupId" — not a real setting | Engineer looks for a setting that doesn't exist; trust in the rest drops | FIFO already processes one batch per message group at a time; use mapping-level `MaximumConcurrency` if needed |
| X2 | 114, 138 | 2 | 30-day TTL on decisions | Refund decisions auto-deleted after 30 days; TTL deletes emit REMOVE stream records | No TTL (or retention-policy value); settlement Lambda ignores `REMOVE` events |
| X3 | 119 | 2 | Flow line says "Lambda (Decision+Settlement)" then a separate settlement Lambda | Unclear whether there are 1 or 2 functions | Two functions: decide and settle |
| X4 | 67 vs 138 | 1, 2 | Table keyed by `event_id` | Stream order is per item, so per-PNR order is lost after DynamoDB | PK `pnr`, SK `event_seq` if settlement needs per-PNR order; else state that it doesn't |
| X5 | 58, 129 | 1, 2 | `MessageDeduplicationId = event_id` (a MUST in the prompt) never stated | Producer retries create duplicate messages inside the 5-minute window | Set `MessageDeduplicationId = event_id` on send |

## Summary

| | Option 1 | Option 2 (to line 140) |
|---|---|---|
| AGENTS.md defects | 15 (D1–D8, D10–D15, D17) | 7 (D1, D6, D7, D9, D11, D15, D16) |
| Most serious | D3/D4 (DLQs can't receive → silent loss), D11 (float money), D12 (speculative fan-out) | D9 (duplicate → DLQ → PNR blocked), D11 (float money), D16 (settlement hop missing) |
| Rules both missed | Naming (AG-18), logging contract (AG-21/22), no-PII logging (AG-23), Decimal money (AG-25) | |

**Root cause:** the prompt pointed to AGENTS.md only implicitly. Next prompt: attach AGENTS.md and add "Apply every rule in AGENTS.md; name resources accelya-m2-suhita-*; Decimal money; logging per LOGGING_CONTRACT.md."
