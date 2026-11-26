# HITL_REVIEW — m2-solution-sqs-lambda-s3-psn

> **Draft prepared by Claude Code for peer review.** The reviewer must confirm every score and the evidence, then sign below.

---

**Artefact:** `day2/outputs/m2-solution-sqs-lambda-s3-psn.md` (design, learner `psn`)
**Reviewer:** `<your-github-handle>`
**Date:** 2026-11-25
**Module:** `M2`
**Lab:** `lab-1` (architecture variants)

**Design under review:** producer → SQS standard (+ DLQ, maxReceiveCount 3) → Lambda `refund-decision` (ReportBatchItemFailures) → S3 `decisions/settlement_date=YYYY-MM-DD/<event_id>.json` (SSE-S3, `If-None-Match: *`). Settlement reads the prefix directly.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 1     | Standard SQS breaks per-PNR ordering; MANUAL_REVIEW has no resolution path; settlement cannot reliably "see every decision" |
| Security       | 2     | ARN-scoped named actions, no passenger fields; but SSE-S3 (not KMS) for PNR data, no queue policy on who may send, SQS/DLQ encryption not stated |
| Observability  | 2     | Logging contract, classified errors, correlation_id into object metadata, DLQ alarm; no metrics, no queue-age or Lambda error alarms |
| Scalability    | 1     | Idempotency keyed on `event_id` + date partition has holes (date rollover, same ticket with new event_id); no ordering under concurrency |
| Cost           | 2     | Right services, near-zero cost; sized at 50/day instead of the stated volume; no cost-per-record measure |
| **TOTAL**      | 8/15  | Correctness and Scalability below 2 |

**Logging contract (from Day 2, mandatory):** N/A for this design document. Run `python3 day2/scripts/check_logs.py <log>` on the handler's output once `day2/src/cancellation/handler.py` is built (`day2/tests/run_and_check.py` must show 6/6).

**Verdict:** REVISE

---

## What the design gets right

- Simple and cheap: 1 Lambda, no servers, reuses the Day 2 SQS-triggered handler.
- `ReportBatchItemFailures` on, visibility timeout 6× the function timeout, DLQ with an alarm.
- S3 **conditional write** (`If-None-Match: *`) for duplicate deliveries, with `412` treated as success and logged as `cancellation.duplicate`.
- Money as a Decimal string with ROUND_HALF_UP to 2 dp; `contract_version` on the output; additive changes only.
- No passenger name or email in the decision object; Block Public Access on the bucket.
- correlation_id carried from the SQS attribute into object metadata and body.
- IAM actions named and scoped to the queue ARN and the `decisions/*` prefix.

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:**
- **3** — matches spec + edge cases tested
- **2** — matches spec; happy path only
- **1** — matches spec but missing field or wrong API name
- **0** — doesn't compile / hallucinated APIs

**Evidence:**
- ✘ **Per-PNR ordering not met.** A *standard* SQS queue does not keep order, and Lambda polls it with several concurrent batches. Two events for the same `pnr` (e.g. re-issue, then cancel) can be decided out of order or at the same moment. The Day 2 prompt context says order matters per PNR; the design does not mention ordering at all.
- ✘ **MANUAL_REVIEW is a dead end.** R-UNKNOWN writes a `MANUAL_REVIEW 0%` object. Because the object is write-once (`If-None-Match`), there is no way to record the reviewer's final APPROVE/REJECT, who reviewed, or when.
- ✘ **"Settlement must see every decision" is not designed.** Read access to a prefix of small JSON files gives no notification of new decisions, no query, and no completeness check (events received = decisions written + DLQ).
- ✘ **Hops not answered.** Only Lambda → S3 has the six answers. SQS → Lambda is deferred to the handler docstring, which does not cover role, payload versioning or failure in six-question form. **Producer → SQS** and **S3 → settlement** are missing entirely.
- ✘ `settlement_date` source is not defined (event field, cancellation time, or processing date?). This drives the idempotency hole below.
- ✘ Rule version is not stored: `refund_rule_id` alone cannot explain an old decision after `refund_rules.json` changes.

---

### Security — `2/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- ✔ Named actions on ARNs; no wildcards; no passenger fields stored.
- ✘ **Who can send a cancellation?** No queue resource policy. Any principal with `sqs:SendMessage` in the account could inject a cancellation and trigger a refund decision. Restrict `SendMessage` to the producer role (`aws:PrincipalArn`) and validate the body against the contract.
- ✘ **SSE-S3 for PNR + refund data.** Accelya policy treats PNR as Highly Confidential: use SSE-KMS with a customer-managed key and a key policy limited to the Lambda and settlement roles.
- ✘ **Queue and DLQ encryption not stated.** The DLQ holds full message bodies, including `fare_amount`. Enable SSE (KMS) and set message retention deliberately.
- ✘ **Settlement read access undefined.** It needs `s3:GetObject` on `decisions/*` and `s3:ListBucket` with an `s3:prefix` condition — not written down. Add a bucket policy that denies non-TLS access.
- ✘ No `data-classification` / `contains-pii` tags on queue, DLQ and bucket.

---

### Observability — `2/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- ✔ Logging contract, `error_type`/`error_code` on errors, `message_id` per record, correlation_id minted when missing.
- ✔ DLQ depth alarm.
- ✘ No EMF metrics: decisions by outcome, MANUAL_REVIEW count, duplicates, decision latency.
- ✘ No alarm on `ApproximateAgeOfOldestMessage` (backlog), Lambda `Errors` or `Throttles`. A stuck consumer would only show up once messages reach the DLQ.
- ✘ No reconciliation metric showing that every event produced exactly one decision.

---

### Scalability — `1/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- ✔ Bounded memory (small messages, batch processing); maintainable (1 Lambda, plain handler).
- ✘ **Idempotency hole 1 — date rollover.** The key is `settlement_date=…/<event_id>.json`. If `settlement_date` is the processing date, a message first tried at 23:59 and redelivered at 00:01 writes to a *different* key. The conditional write does not see the first object, so the same event gets two decisions. Fix: key on `event_id` alone, or take `settlement_date` from the event.
- ✘ **Idempotency hole 2 — same ticket, new event_id.** A producer retry or double-click that mints a new `event_id` for the same `ticket_number` produces two refund decisions. Add a one-decision-per-`ticket_number` guard (a conditional write keyed on the ticket, or a DynamoDB uniqueness check).
- ✘ Concurrent batches for the same PNR (see Correctness) — not safe under load.
- ✘ `409 ConditionalRequestConflict` (concurrent conditional writes to the same key) is not handled. It should be retried, not treated as an error or as success.
- ✘ Not tested at 10×. Thousands of small objects per day also make prefix listing and later Athena queries slow without a manifest or compaction.

---

### Cost — `2/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- ✔ SQS + Lambda + S3 is the lightest fit; no fixed monthly cost.
- ✘ Sized at **50 cancellations/day**; the Day 2 context is 2,000/day with disruption peaks (and the team discussed 60,000/day). At 60K/day (1.8M/month) the estimate is ~$15/month: S3 PUT ≈ $9, SQS ≈ $2, Lambda with batch 10 ≈ $1, logs ≈ $1, KMS ≈ $2.
- ✘ No cost-per-decision measure (needs a `Decisions` metric).

---

## If REVISE: what to change

1. **Correctness / Scalability** — Switch to an **SQS FIFO** queue with `MessageGroupId = pnr` and `MessageDeduplicationId = event_id`. On failure, follow the handler docstring's FIFO rule: stop at the first failure and return it and every later messageId.
2. **Scalability** — Make the S3 key independent of processing time: `decisions/<event_id>.json`, or `settlement_date` taken from the event. Add a one-decision-per-`ticket_number` guard. Retry on `409`.
3. **Correctness** — Design MANUAL_REVIEW: write review items to a `reviews/pending/` prefix (or a small DynamoDB table). Record the final decision as a new object `decisions/<event_id>.final.json` with reviewer and time, keeping the original. Alarm when a review is older than its SLA.
4. **Correctness** — Define how settlement sees decisions: an S3 event notification or EventBridge feed per new decision, plus a daily manifest with counts for reconciliation. Answer the six questions for Producer → SQS, SQS → Lambda and S3 → settlement.
5. **Security** — Add a queue policy restricting `SendMessage` to the producer role; use SSE-KMS (customer-managed key) on the bucket, queue and DLQ; deny non-TLS; tag `data-classification=highly-confidential`; define the settlement read role with an `s3:prefix` condition.
6. **Observability** — Add EMF metrics (`Decisions` by outcome, `ManualReview`, `Duplicates`, `DecisionLatencyMs`) and alarms on queue age, Lambda errors and throttles.
7. **Cost** — Re-estimate at the real volume and report cost per 1,000 decisions from the `Decisions` metric.
8. **Correctness** — Store `rules_version` (deploy version or rules-file hash) on every decision.

With items 1–5: Correctness 2, Security 3, Observability 2, Scalability 2, Cost 2 = **11/15 — still REVISE**. Adding item 6 (Observability 3) and item 7 (Cost 3) gives **13/15, every dim ≥2 → PASS**.

**Next iteration prompt addition:** `Order matters per pnr: use SQS FIFO with MessageGroupId = pnr. Idempotency must not depend on processing time and must guarantee one refund decision per ticket_number. Design the MANUAL_REVIEW resolution path and how settlement is notified of and reconciles every decision. Answer the six service-boundary questions for every hop, including producer -> SQS and S3 -> settlement. Use SSE-KMS with a customer-managed key for PNR data and restrict who can send to the queue. Size for 2,000/day with peaks of 50/minute and show cost per 1,000 decisions.`

---

**Human reviewer sign-off:** ☐ scores checked ☐ evidence checked — name: `________` date: `________`

*Pass bar: ≥12/15 AND every dim ≥2.*
