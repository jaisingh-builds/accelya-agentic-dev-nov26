# HITL_REVIEW — m2-arch-final (cancellation → refund → settlement)

> **Reviewer note:** this design was drafted with an AI assistant. The human reviewer must read it
> independently and confirm or change every score below before signing off.

---

**Artefact:** `day2/reviews/m2-arch-final-suhita.md`
**Reviewer:** `suhita`
**Date:** 2026-11-25
**Module:** `M2`
**Lab:** `lab-1` (final architecture after two Bedrock iterations and review)
**Previous reviews:** v1 Option 1 6/15 REVISE · v2 AGENTS.md review: Option 1 15 defects, Option 2 7 defects

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 2     | All 5 hops answered; rules, Decimal money, duplicates and invalid records handled; idempotency key and HOLD coverage have gaps (F1, F2) |
| Security       | 3     | Every role named actions on ARN-scoped resources; TLS-only bucket condition; encryption on SQS/DynamoDB/S3; PII never stored or logged |
| Observability  | 2     | Contract-conformant JSON logs, classified errors with `error_type`, alarms; metrics via log filters only, no Powertools/EMF yet |
| Scalability    | 2     | Idempotent writes, bounded batches, SQS absorbs bursts, overwrite-safe S3; not tested at 10× |
| Cost           | 3     | Fewest billable parts, Streams free to Lambda, ≈ $0.50/month, cost per record measurable |
| **TOTAL**      | 12/15 |                                                                                             |

**Logging contract (from Day 2, mandatory):** N/A — design document, no log output yet. Section 8 specifies the contract shape (required keys, allowed keys, event names, never-log list); verify with `py day2\scripts\check_logs.py` once built.

**Verdict:** **PASS (design)** — 12/15, every dimension ≥ 2. Build may start once F1–F4 below are resolved.

---

## Per-dimension detail

### Correctness — `2/3`

**Anchors:** 3 matches spec + edge cases tested · 2 matches spec; happy path only · 1 missing field or wrong API · 0 hallucinated APIs

**Evidence:**
- Matches the spec: FIFO per PNR, partial batch failures with the FIFO "failed + every later ID" rule, rules in order, Decimal ROUND_HALF_UP, settlement exactly once per `event_id`.
- Edge cases designed (duplicate, invalid body, throttling, REMOVE events, DLQ) but not tested — it's a design.
- **F1:** idempotency condition is on `decision_key = <cancellation_timestamp>#<event_id>`. If the producer resends the same `event_id` with a different timestamp, the key differs and the event is decided twice.
- **F2:** HOLD marker is written only on validation failure with a readable `pnr`. A record that exhausts 5 receives through repeated throttling, or whose body isn't JSON, reaches the DLQ with no HOLD — later events for that PNR still proceed.
- Section 6 says to return failed + later IDs, but should also say later records are **not processed** in that invocation.

### Security — `3/3`

**Anchors:** 3 ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged · 2 no wildcards · 1 some wildcards · 0 `*`

**Evidence:**
- Decider and settlement roles: named actions, exact ARNs (queue, table, stream, bucket prefix, DLQ, own log group). No managed policies, no wildcards.
- Condition: TLS-only bucket policy (`aws:SecureTransport`); public-access block; `BucketOwnerEnforced`.
- SSE on SQS, DynamoDB, S3; PITR on the table.
- PII handled explicitly: `passenger_name`, `contact_email`, `fare_amount` never stored or logged; `refund_amount` stored but never logged.
- No secrets; ARNs use `${AWS::AccountId}`.
- Gap (not score-limiting): **F3** — read access for the settlement team to the S3 prefix is not designed.

### Observability — `2/3`

**Anchors:** 3 powertools Logger + correlation_id + EMF + classified errors · 2 JSON logs + classified errors; no metrics yet · 1 JSON logs only · 0 print / silent except

**Evidence:**
- One JSON object per line with `ts, level, service, correlation_id, boundary, message`; allowed keys only; dotted event names.
- Every error path classified (`InvalidCancellation`, `ClientError` + `error_code`).
- correlation_id from SQS attribute → DynamoDB attribute → S3 metadata: traceable end to end.
- Alarms on DLQ depth, iterator age, decider errors.
- Not 3: no Powertools Logger or EMF metrics (course introduces them on Day 4); decisions-per-rule is a log metric filter.

### Scalability — `2/3`

**Anchors:** 3 idempotent + bounded memory + maintainable + tested at 10× · 2 idempotent + bounded; maintainability OK · 1 idempotent only · 0 non-idempotent / unbounded

**Evidence:**
- Idempotent decision write (conditional) and settlement write (key = `event_id`) — subject to F1.
- Bounded: batch 10 (decider) / 100 (settlement), 256 MB, records processed one at a time.
- Bursts of 50/min buffered by SQS; 4-day retention.
- Maintainable: plain functions, 2 Lambdas, one SAM template.
- Not 3: no 10× load test; FIFO throughput per message group is serial by design (fine at this volume, untested).

### Cost — `3/3`

**Anchors:** 3 right service + sampling + cost-per-record measurable · 2 right service, no sampling · 1 cost not considered · 0 wrong service

**Evidence:**
- Pay-per-request services only; no EventBridge, Pipes or API Gateway.
- ≈ $0.50/month at 60k events, itemised; mostly inside the free tier.
- Cost per record measurable (SQS requests, Lambda invocations, one PUT per decision).
- Sampling not applicable (every decision must be recorded).

---

## Must-fix before build

1. **Correctness (F1)** — Make idempotency independent of the timestamp: conditional write on a separate item `pnr / EVENT#<event_id>` in the same `TransactWriteItems` as the decision, or use `event_id` alone as the idempotency key with a GSI on `pnr + cancellation_timestamp` for ordering.
2. **Correctness (F2)** — Write the HOLD marker whenever a record for a known `pnr` is returned as a failure on its last allowed receive (`ApproximateReceiveCount` ≥ maxReceiveCount), not only on validation errors; document that non-JSON bodies (no `pnr`) cannot be held and go to manual DLQ review.
3. **Security (F3)** — Define how the settlement team reads decisions: a read-only role with `s3:GetObject` / `s3:ListBucket` on the `decisions/` prefix (or Athena over it).
4. **Business sign-off (F4)** — HOLD rule (section 5) and the meaning of `settlement_date` (UTC decision date vs airline settlement calendar).

**Should-fix (to reach 3s):** add Powertools Logger with a contract formatter + EMF metrics (Day 4); a 10× burst test (500/min) on the built stack; unit tests for duplicate, invalid, HOLD and throttling paths.

**Next iteration prompt addition:** n/a — design finalised by hand; next artefact is the SAM template and handlers, reviewed with this template.

---

*Pass bar: ≥12/15 AND every dim ≥2.*
