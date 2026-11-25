# HITL_REVIEW — m1-arch-options-dc

> **Draft prepared by Claude Code.** A human reviewer must check every score and the evidence, then sign below. Nothing is merged on this draft alone.

---

**Artefact:** `day1/outputs/m1-arch-options-dc.md` (Bedrock, `us.anthropic.claude-sonnet-4-5-20250929-v1:0`, 549/1812 tokens)
**Reviewer:** `<your-github-handle>`
**Date:** 2026-11-25
**Module:** `M1`
**Lab:** `lab-1`

**Under review:**
- **Option A:** S3 → EventBridge → Lambda → DynamoDB → API Gateway → Lambda
- **Option B:** S3 → Lambda → Kinesis Firehose → S3 (processed) → Athena → QuickSight

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 1     | Wrong IAM mechanism on push hops ("S3 service role", "EventBridge execution role"); DLQs named but never configured |
| Security       | 2     | Named actions, no wildcards; but finance API has no auth, resources not ARN-scoped, PII not addressed |
| Observability  | 1     | correlation_id minted from S3 request id (uploader's id lost); no JSON log contract, metrics or alarms |
| Scalability    | 0     | Neither option is idempotent: A overwrites counts (PutItem), B re-appends a re-sent file |
| Cost           | 1     | A fits the workload; B (Firehose + Glue + Athena + QuickSight) is oversized for 3 files/day; cost figures unsupported |
| **TOTAL**      | 5/15  | Four dims below 2 |

**Logging contract (from Day 2, mandatory):** N/A — design artefact, no log file to check. The design must state that every Lambda follows `docs/LOGGING_CONTRACT.md`.

**Verdict:** REVISE

---

## Per-dimension detail

### Correctness — `1/3`

**Anchors:**
- **3** — matches spec + edge cases tested
- **2** — matches spec; happy path only
- **1** — matches spec but missing field or wrong API name
- **0** — doesn't compile / hallucinated APIs

**Evidence:**
- ✘ S3 → EventBridge, EventBridge → Lambda and S3 → Lambda list a "service role" / "execution role". These hops are authorised by a **resource policy** on the Lambda (`lambda:InvokeFunction`), not a role (see `docs/service-boundary-6q.md` worked example).
- ✘ "DLQ after 2 retries" on async hops, but no on-failure destination or DLQ is part of either design.
- ✘ Option B: "Athena cold start 8–15 s" is not a documented Athena behaviour; a Glue crawler appears in the comparison but not in the service list.
- ✔ Both options meet "keep raw/ unchanged" and expose counts per `airline_code` to finance.

---

### Security — `2/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- ✔ Named actions per hop (`s3:GetObject`, `dynamodb:PutItem`, `firehose:PutRecordBatch`, `athena:StartQueryExecution`), no wildcards.
- ✘ Option A's finance REST API has no authoriser (IAM, Cognito or API key) — anyone with the URL could read counts.
- ✘ Resources are not ARN-scoped (which bucket prefix, which table).
- ✘ PII not addressed: no encryption at rest for DynamoDB/Firehose/processed bucket, no data-classification tags. Option B's processed bucket must hold counts only, never rows with PNRs or `fare_amount`.

---

### Observability — `1/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- ✘ correlation_id "generated from s3:requestId" / "request-id header": ignores `x-amz-meta-correlation-id` set by the uploader, so the agency's id is lost at the first hop.
- ✘ No mention of the logging contract (`ts, level, service, correlation_id, boundary, message`) or classified errors with `error_type`.
- ✘ No metric (e.g. `TicketsIssued` per `airline_code`) and no alarm on DLQ depth or Firehose delivery errors.
- ✔ Option B carries correlation_id inside each JSON record through Firehose.

---

### Scalability — `0/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- ✘ Option A: `PutItem` on (`airline_code`, date) — a second file for the same key overwrites the first count; a re-delivered event is applied again. The model names this risk but does not fix the design.
- ✘ Option B: a re-sent file appends a second set of records; Athena counts both.
- ✔ Both read the CSV as a stream (bounded memory) and scale per file.
- Fix: `UpdateItem ADD` with a condition on the S3 object key (or an `etag` dedup table) makes A idempotent.

---

### Cost — `1/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- ✔ Option A (Lambda + DynamoDB on-demand) is pay-per-use and fits ~3 small files/day.
- ✘ Option B adds Firehose, Glue, Athena and QuickSight (QuickSight has per-user monthly pricing) for 3 files/day — oversized.
- ✘ "$2–3 / $8–12 per month" has no stated assumptions; not usable for a decision.
- ✘ No cost-per-record measure.

---

## If REVISE: what to change

1. **Correctness** — Replace "service/execution role" on push hops with the Lambda resource policy; add an on-failure destination (SQS DLQ) to every async Lambda hop.
2. **Scalability** — Option A: `UpdateItem ADD` conditional on the object key; Option B: dedup by object key before Firehose.
3. **Observability** — Read `x-amz-meta-correlation-id` first, mint only if missing; state the logging contract with Powertools Logger and classified errors; add a `TicketsIssued` EMF metric and a DLQ-depth alarm.
4. **Security** — Add an IAM or Cognito authoriser on the finance API; ARN-scope every resource; SSE on table/stream/bucket; tag `data-classification`.
5. **Cost** — Drop QuickSight/Glue from Option B or justify them; give cost assumptions (requests/month, storage).

With all five items: Correctness 2, Security 3, Observability 3, Scalability 2, Cost 2 → **12/15, every dim ≥2 → PASS**. Skipping any one item leaves the design at REVISE.

**Next iteration prompt addition:** `Push hops into Lambda are authorised by the Lambda resource policy, not a role. Every write must be idempotent on the S3 object key. Take correlation_id from x-amz-meta-correlation-id, mint only if missing. Every async Lambda hop has an SQS on-failure destination. The finance API needs an authoriser. Prefer the fewest services that meet a 5-minute SLA for 3 files/day; state cost assumptions.`

---

**Human reviewer sign-off:** ☐ scores checked ☐ evidence checked — name: `________` date: `________`

*Pass bar: ≥12/15 AND every dim ≥2.*
