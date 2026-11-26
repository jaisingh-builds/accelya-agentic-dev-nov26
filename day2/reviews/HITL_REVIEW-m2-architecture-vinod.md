# HITL_REVIEW - m2-architecture-vinod

**Artefact:** `day2/reviews/m2-architecture-vinod.svg` (cancellation refund-decision architecture)
**Reviewer:** akhil
**Date:** 2026-11-24
**Module:** M2
**Lab:** lab-1 (architecture)

---

## The score (0-3 per dim · PASS = >=12/15 AND every dim >=2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 3     | FIFO dedup + conditional PutItem + Decimal ROUND_HALF_UP; invalid->batchItemFailures, dup event_id->ack, manual-review route |
| Security       | 3     | One role per component, named actions ARN-scoped (no "*"), resource policies w/ conditions, SSE+TLS, PII stripped in decide |
| Observability  | 2     | JSON logging contract v1.1 + correlation_id + classified errors + alarms, BUT metrics explicitly deferred ("Day 4, Powertools EMF") |
| Scalability    | 2     | Idempotent end-to-end + bounded (256 MB, reserved concurrency 5); no evidence of a 10x load test, and conc=5 may throttle an extreme burst |
| Cost           | 3     | Workload-appropriate serverless; cost-per-record stated (~$1.85/mo at 90k); 1 of 10 Lambdas |
| **TOTAL**      | 13/15 | Strong, production-grade design; resolves the Option-1 BLOCKERs                              |

**Logging contract (mandatory):** `python3 day2/scripts/check_logs.py <log>` -> **N/A - not runnable on a diagram.** The SVG *specifies* contract v1.1 (correlation_id + boundary on every line, PII/fare never logged). Must be verified against real log output once the handler exists; until then Observability is capped by the absence of emitted logs/metrics.

**Verdict:** PASS

---

## Per-dimension detail

### Correctness - 3/3
**Anchors:** 3 = matches spec + edge cases; 2 = happy path only.
**Evidence:**
- Idempotency designed three ways: FIFO `dedup = event_id`, conditional `PutItem`, consumers keyed on `event_id` - a redelivery cannot double-apply a refund.
- Edge cases are explicit in the diagram: invalid record -> `batchItemFailures`; duplicate `event_id` -> `ConditionalCheckFailed = ack`; poison message -> DLQ after 3 receives; `MANUAL_REVIEW` routed to its own queue.
- Money is deterministic: `Decimal ROUND_HALF_UP` noted on the decide Lambda.
- **Verify in code:** FIFO + `ReportBatchItemFailures` requires stop-at-first-failure (return that id AND every later id in the group); the diagram shows batch failures but not this FIFO-specific ordering rule.

### Security - 3/3
**Anchors:** 3 = ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged.
**Evidence:**
- "One role per component, named actions on ARN-scoped resources, no '*'" - meets the AGENTS.md IAM rule exactly.
- Resource policies with conditions: queue = producer role only, bus = pipe role only, targets = rule ARN only; TLS enforced via `aws:SecureTransport`.
- Encryption (SSE) on all queues, DLQs, DynamoDB, archive.
- PII boundary is explicit: stripped in decide; only the inbound queue + its DLQ hold it (4 / 14 days). No secrets (env vars, `${AWS::AccountId}`).

### Observability - 2/3
**Anchors:** 3 = Powertools Logger + correlation_id + EMF + classified errors; 2 = JSON logs + classified errors, no metrics yet.
**Evidence:**
- JSON per logging contract v1.1, `correlation_id` + boundary on every line, 30-day retention; explicit never-log list (body, passenger_name, contact_email, fare_amount, raw exception text).
- Good alarm coverage: DLQ depth > 0, oldest-message-age > 240 s, Lambda Errors/Throttles, Pipe ExecutionFailed, EventBridge FailedInvocations.
- **Why not 3:** metrics (Powertools EMF count by `decision`/`refund_rule_id`) are explicitly deferred to Day 4, so they are not present yet - this is exactly the anchor-2 state.

### Scalability - 2/3
**Anchors:** 3 = idempotent + bounded + maintainable + tested at 10x; 2 = idempotent + bounded; maintainability OK.
**Evidence:**
- Idempotent end-to-end and bounded (256 MB, reserved concurrency 5); maintainable (1 Lambda, clear 4-zone layout).
- **Why not 3:** no evidence of a 10x (~500/min) load test. Also reserved concurrency 5 on a FIFO source bounds per-group throughput; under an extreme disruption burst this could grow oldest-message-age toward the 240 s alarm - worth a deliberate load test.

### Cost - 3/3
**Anchors:** 3 = workload-appropriate + cost-per-record measurable.
**Evidence:**
- All serverless, pay-per-use; no idle always-on component.
- Cost is quantified on the diagram: ~$1.85/month at 90,000 cancellations; uses 1 of the 10 sandbox Lambdas.

---

## PASS - recommended hardening before implementation (not blockers)

1. **Correctness** - Implement FIFO partial-batch semantics correctly: on first failure in a message group, return that `messageId` and all later ones; add a unit test for it.
2. **Observability** - Land the Powertools EMF metrics (count by `decision` / `refund_rule_id`) and run `day2/scripts/check_logs.py` against real output to prove CONFORMANT; that lifts this dim to 3.
3. **Scalability** - Run a 10x burst test and confirm oldest-message-age stays < 240 s with reserved concurrency 5; tune if needed.

**Next iteration prompt addition:** "Include the FIFO ReportBatchItemFailures stop-at-first-failure rule, emit Powertools EMF metrics by decision and refund_rule_id, and state the load-test result at 10x peak."

---

*Pass bar: >=12/15 AND every dim >=2. Result: 13/15, min dim 2 -> PASS.*
