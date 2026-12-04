# HITL_REVIEW — m2-arch-variants (Option 1)

---

**Artefact:** `day2/outputs/m2-arch-variants-suhita-suhita.md` — Option 1: SQS FIFO per PNR → Lambda → DynamoDB → Streams → Lambda → S3
**Reviewer:** `suhita`
**Date:** 2026-11-25
**Module:** `M2`
**Lab:** `lab-1`
**Model:** `us.anthropic.claude-sonnet-4-5-20250929-v1:0` (Bedrock Converse, 534 in / 1700 out tokens). Answer truncated: Option 1 complete, Option 2 cut after its service list, Option 3 and the comparison missing.

---

## Hop-by-hop check (six service-boundary questions)

| Hop | Verdict | Why |
|---|---|---|
| 1 API Gateway → Router Lambda | VAGUE | Adds a public API the requirement never asked for; no authentication; "API Gateway execution role" is really a Lambda resource-based permission |
| 2 Router → SQS FIFO | WRONG | Services list says "one FIFO queue per PNR"; correct design is ONE FIFO queue with `MessageGroupId = pnr` (which this hop itself uses). IAM on wildcard `refund-queue-*.fifo` |
| 3 SQS FIFO → Decision Lambda | VAGUE | No `ReportBatchItemFailures`; throwing an exception retries the whole batch. Doesn't say that a message moved to the DLQ breaks per-PNR order |
| 4 Decision Lambda → DynamoDB | OK | `PutItem` keyed on `event_id` is idempotent on redelivery |
| 5 DynamoDB Streams → Settlement Lambda | VAGUE | Stream order is per item (`event_id`), not per PNR, so the order won at ingress is lost; "unprocessed records logged" instead of an on-failure destination |
| 6 Settlement Lambda → S3 | WRONG | "Duplicate writes are acceptable" — a duplicated decision in a settlement report can mean a double refund |

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 1     | Queue-per-PNR contradicts its own `MessageGroupId = pnr`; FIFO failure semantics wrong; duplicates "acceptable" in settlement |
| Security       | 1     | Wildcard queue resource, no ARNs on any role, public API with no auth; PII handling in logs not addressed |
| Observability  | 1     | Uses business key `event_id` as correlation_id; no `correlation_id` message attribute; no log fields, error types or metrics |
| Scalability    | 1     | Decision write idempotent and SQS absorbs the 50/min burst, but queue-per-PNR can't scale and the S3 output isn't idempotent |
| Cost           | 2     | Serverless, pay-per-use, right size for 2,000/day; cost figures overstated (~$13/month) and API Gateway adds cost not needed |
| **TOTAL**      | 6/15  |                                                                                             |

**Logging contract (from Day 2, mandatory):** N/A — architecture document, no log output. Design does not specify contract fields (`correlation_id`, `boundary`, `error_type`), so Observability is capped low regardless.

**Verdict:** **REVISE** (6/15; four dimensions below 2)

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:** 3 matches spec + edge cases · 2 matches spec, happy path · 1 missing field or wrong API · 0 hallucinated APIs

**Evidence:**
- "SQS FIFO queues (one per PNR)" — thousands of queues a day, each needing its own Lambda event source mapping; not buildable. The ordering requirement is met by ONE FIFO queue with `MessageGroupId = pnr`.
- Hop 3 relies on throwing an exception; the course spec needs `ReportBatchItemFailures`, and on FIFO the handler must stop at the first failure and return it plus every later messageId.
- Hop 6 accepts duplicate settlement records — wrong for money.
- Good: refund decision values (APPROVE / REJECT / MANUAL_REVIEW) and per-PNR ordering intent are understood; the burst is buffered by SQS.

### Security — `1/3`

**Anchors:** 3 ARN-scoped + named verbs + Conditions · 2 no wildcards · 1 some wildcards · 0 `*`

**Evidence:**
- `sqs:SendMessage` on `refund-queue-*.fifo` (wildcard); other roles name actions but no resource ARNs.
- Public API Gateway endpoint with no authorizer, API key or IAM auth.
- No encryption (SQS SSE, DynamoDB, S3) or TLS-only bucket policy mentioned.
- DynamoDB item and S3 file include `ticket_number` / `refund_amount` with no statement about who can read them.

### Observability — `1/3`

**Anchors:** 3 powertools + correlation_id + EMF + classified errors · 2 JSON logs + classified errors · 1 JSON logs only · 0 print / silent except

**Evidence:**
- correlation_id = `event_id` (a business identifier) plus Lambda request IDs — not a correlation_id carried in SQS `messageAttributes` as the course spec requires.
- No log format, no `boundary` / `error_type`, no metrics (decisions per rule, DLQ depth, stream iterator age).
- Good: `event_id` is written into the DynamoDB item and every S3 line, so a decision can be traced.

### Scalability — `1/3`

**Anchors:** 3 idempotent + bounded + maintainable + 10× tested · 2 idempotent + bounded · 1 idempotent only · 0 non-idempotent / unbounded

**Evidence:**
- Decision write is idempotent (`event_id` partition key) — earns the 1.
- S3 settlement output is explicitly non-idempotent (duplicates accepted).
- Queue-per-PNR multiplies queues and event source mappings with traffic.
- Per-PNR order is lost after DynamoDB Streams (ordered per item, not per PNR).

### Cost — `2/3`

**Anchors:** 3 right service + sampling + cost-per-record measurable · 2 right service, no sampling · 1 cost not considered · 0 wrong service

**Evidence:**
- All serverless and pay-per-use; scale fits 2,000/day with 50/min bursts.
- Cost driver named (DynamoDB writes + Lambda) but figures are overstated by roughly 10–100× at this volume.
- API Gateway + an extra Router Lambda add cost and moving parts the requirement doesn't need.

---

## If REVISE: what to change

1. **Correctness** — Use ONE SQS FIFO queue (+ DLQ) with `MessageGroupId = pnr`, `MessageDeduplicationId = event_id`. Enable `ReportBatchItemFailures`; on failure return that record and every later messageId. Treat settlement output as exactly-once per `event_id` (overwrite by key, never append duplicates).
2. **Security** — Scope every statement to a resource ARN (one queue ARN, one table ARN, `arn:aws:s3:::<bucket>/settlement/*`); add an authorizer or drop API Gateway and let the producer send to SQS directly; SSE on SQS / DynamoDB / S3.
3. **Observability** — Carry `correlation_id` in SQS `messageAttributes` (mint only if absent); log per `docs/LOGGING_CONTRACT.md` with `message_id`, `boundary`, `error_type`; alarm on DLQ depth and stream iterator age.
4. **Scalability** — Key the decisions table (or a sequence attribute) by `pnr` so downstream order per PNR is preserved; make the settlement writer idempotent.

**Next iteration prompt addition:**
`Use ONE SQS FIFO queue with MessageGroupId = pnr (never a queue per PNR). Enable ReportBatchItemFailures. Settlement output must be exactly-once per event_id. correlation_id travels in SQS messageAttributes. Scope every IAM statement to a resource ARN. Max 600 words, tables only, no example payloads.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
