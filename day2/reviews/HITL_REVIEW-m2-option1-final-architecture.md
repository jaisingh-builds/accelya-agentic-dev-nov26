# HITL_REVIEW - m2-option1-final-architecture

**Artefact:** `day2/design/m2-option1-final-architecture.md` (remediated Option 1 architecture)
**Reviewer:** akhil
**Date:** 2026-11-24
**Module:** M2
**Lab:** lab-1 (architecture)

> Note: this is a self-review of the remediation design, held to the same bar as the
> vinod review. It is intentionally not inflated.

---

## The score (0-3 per dim · PASS = >=12/15 AND every dim >=2)

| Dim            | Score | Evidence (one line per dim)                                                                      |
|----------------|-------|--------------------------------------------------------------------------------------------------|
| Correctness    | 2     | Idempotent conditional PutItem + Decimal + first-match + ReportBatchItemFailures, BUT dual-write (PutItem then separate PutEvents) has no transactional outbox |
| Security       | 2     | ARN-scoped named actions per hop + PII kept in boundary + SSE-KMS, BUT no resource policies / TLS (SecureTransport) conditions specified |
| Observability  | 2     | JSON logging contract, correlation_id + message_id, DLQ depth alarm; no metrics (EMF)            |
| Scalability    | 1     | Idempotent, but no bounded memory / reserved concurrency stated and no load test                 |
| Cost           | 1     | Serverless + workload-appropriate, but the design document does not quantify or consider cost    |
| **TOTAL**      | 8/15  | Fixes the AGENTS.md BLOCKERs, but a less mature artefact than vinod's                             |

**Logging contract (mandatory):** `python3 day2/scripts/check_logs.py <log>` -> **N/A - not runnable on a design doc.** Contract is specified but unverified.

**Verdict:** REVISE

---

## Per-dimension detail

### Correctness - 2/3
**Anchors:** 3 = matches spec + edge cases tested; 2 = happy path only.
**Evidence:**
- Strong: idempotency via conditional `PutItem(attribute_not_exists(event_id))`, deterministic money (`Decimal`, `ROUND_HALF_UP`, 2dp string), first-match-wins rule order, `ReportBatchItemFailures` on the SQS boundary.
- **Gap (why not 3):** the Lambda both writes DynamoDB and calls `events:PutEvents` directly - a **dual-write**. If `PutEvents` fails after the item is written, the decision is recorded but never published; a whole-record retry then risks a double-publish. vinod's DynamoDB Streams -> EventBridge Pipe (transactional outbox) avoids this; this design does not.
- Standard (non-FIFO) queue means out-of-order resends/superseding decisions are not addressed beyond idempotency.

### Security - 2/3
**Anchors:** 3 = ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged.
**Evidence:**
- Present: per-hop ARN-scoped named actions (no wildcards), `fare_amount`/`pnr` kept inside the trust boundary, SSE-KMS on queue/topic, encrypted DynamoDB.
- **Why not 3:** no resource policies (e.g. queue = producer only, topic = rule only), no TLS enforcement (`aws:SecureTransport`) condition, and KMS key ownership/rotation not stated - all of which vinod specified.

### Observability - 2/3
**Anchors:** 3 = Powertools Logger + correlation_id + EMF + classified errors; 2 = JSON logs + classified errors, no metrics.
**Evidence:**
- JSON logging contract, `service = accelya-m2-cancellation`, `correlation_id` + `message_id` on every line; explicit never-log list; DLQ depth alarm + boundary-tagged ERROR logs.
- **Why not 3:** no metrics (EMF count by decision / refund_rule_id), and only one alarm named vs vinod's full alarm set (oldest-message-age, Lambda errors/throttles, FailedInvocations).

### Scalability - 1/3
**Anchors:** 3 = idempotent + bounded + maintainable + tested at 10x; 2 = idempotent + bounded; 1 = idempotent only.
**Evidence:**
- Idempotent end-to-end (conditional write).
- **Why only 1:** the design does not state Lambda memory, reserved concurrency, or any backpressure bound, and there is no load test. "Bounded" is unmet as written, so it cannot reach 2.

### Cost - 1/3
**Anchors:** 3 = workload-appropriate + cost-per-record measurable; 1 = workload-appropriate, cost not considered.
**Evidence:**
- Services are serverless and appropriate for ~2,000/day.
- **Why only 1:** the document itself contains no cost figure or cost-per-record (the earlier ~$50/mo estimate lives in the analysis chat, not in this artefact). vinod's diagram quantifies it on the page.

---

## REVISE: what to change

1. **Correctness** - Replace the direct `PutEvents` with a transactional outbox: DynamoDB Streams -> EventBridge Pipe (filter INSERT, map item to detail). Removes the dual-write gap.
2. **Scalability** - State Lambda memory (e.g. 256 MB) and reserved concurrency, and record a 10x burst test result against the 5-min (240 s) target.
3. **Cost** - Put the cost-per-record on the artefact (e.g. ~$ /month at 90k cancellations) and confirm Lambda count against the 10-function sandbox cap.
4. **Security** - Add resource policies (queue = producer role only, topic/bus = rule/pipe role only) and enforce TLS via `aws:SecureTransport`.
5. **Observability** - Add Powertools EMF metrics (count by decision / refund_rule_id) and the fuller alarm set; then run `check_logs.py` to prove CONFORMANT.

**Next iteration prompt addition:** "Use a DynamoDB Streams -> EventBridge Pipe outbox instead of a direct PutEvents; specify Lambda memory + reserved concurrency; put cost-per-record on the diagram; add resource policies + TLS conditions; emit EMF metrics by decision and refund_rule_id."

---

## Comparison to vinod (same rubric)

| Dim | this design | vinod | Why vinod leads |
|-----|-------------|-------|-----------------|
| Correctness | 2 | 3 | Transactional outbox (Streams+Pipe) vs dual-write; FIFO dedup |
| Security | 2 | 3 | Resource policies + TLS conditions |
| Observability | 2 | 2 | Tie - both defer metrics to Day 4 |
| Scalability | 1 | 2 | vinod states bounds (256 MB, reserved conc. 5) |
| Cost | 1 | 3 | vinod quantifies ~$1.85/mo on the artefact |
| **TOTAL** | **8/15 REVISE** | **13/15 PASS** | More mature, production-grade artefact |

*Pass bar: >=12/15 AND every dim >=2. Result: 8/15, two dims <2 -> REVISE.*
