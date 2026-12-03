# HITL_REVIEW — m1-arch-options (Option 1)

---

**Artefact:** `day1/outputs/m1-arch-options-suhita.md` — Option 1: S3 → EventBridge → Lambda → DynamoDB → QuickSight
**Reviewer:** `suhita`
**Date:** 2026-11-24
**Module:** `M1`
**Lab:** `lab-1`
**Model:** `us.anthropic.claude-sonnet-4-5-20250929-v1:0` (Bedrock Converse, 404 in / 1200 out tokens — answer truncated in Option 2; Option 1 complete)

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 3     | Meets the requirement end to end: per-airline ticket count visible to finance; all 4 hops answered against the six questions |
| Security       | 1     | IAM actions named but no resource ARNs; QuickSight gets table-wide `dynamodb:Scan`; raw-file immutability not addressed |
| Observability  | 2     | correlation_id carried on hops 1–3 and stored on the DynamoDB item; but it is the object key and is dropped at QuickSight |
| Scalability    | 1     | Not idempotent per airline/day (key is the file); Lambda timeout 5 min = the 5-min SLA |
| Cost           | 3     | All serverless, pay-per-use; DynamoDB item per file is tiny; fits 2 files/day                |
| **TOTAL**      | 10/15 |                                                                                             |

**Logging contract (from Day 2, mandatory):** N/A — architecture document, no log output to check.
*A non-conformant artefact scores at most 1 on Observability.*

**Verdict:** **REVISE** (10/15, and Security and Scalability are below 2)

---

## Per-dimension detail

### Correctness — `3/3`

**Anchors:**
- **3** — matches spec + edge cases tested
- **2** — matches spec; happy path only
- **1** — matches spec but missing field or wrong API name
- **0** — doesn't compile / hallucinated APIs

**Evidence:**
- Delivers the business outcome: ticket count per `airline_code` lands in DynamoDB and is shown to finance on a dashboard.
- Every hop (S3→EventBridge, EventBridge→Lambda, Lambda→DynamoDB, DynamoDB→QuickSight) has all six boundary answers.
- `fare_amount` explicitly excluded from the stored item.
- Two risks named (cold start + parse time vs SLA, DynamoDB throttling).

---

### Security — `1/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- Actions are named (`dynamodb:PutItem`, `lambda:InvokeFunction`) but no role is scoped to a resource ARN — effectively `Resource: *`.
- QuickSight role gets `dynamodb:Scan` + `dynamodb:Query` on the whole table.
- "S3 service role with `events:PutEvents`" is not how S3 → EventBridge works (bucket-level EventBridge notification, no role).
- Must "keep every file unchanged for audit" not addressed: no versioning, Object Lock or deny-delete policy on `raw/`.
- No mention of encryption at rest or TLS-only bucket policy.

---

### Observability — `2/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- correlation_id defined for every hop and persisted on the DynamoDB item — a count can be traced back to its file.
- Weakness: correlation_id = S3 object key, so a re-upload of the same file name reuses the ID; course convention `x-amz-meta-correlation-id` not used.
- Weakness: correlation_id not propagated to QuickSight; no log fields, error types or metrics (e.g. files processed, rows counted, SLA latency) specified.

---

### Scalability — `1/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- Item key is `FILE#<key>` / `AIRLINE#QF`: a re-upload overwrites that file's row (good), but the 2 daily files for QF are never summed into one per-airline, per-day count.
- No `issue_date` / `settlement_date` in the key, so finance can't see "QF today" without scanning.
- Lambda timeout 5 min equals the 5-min SLA — any slow parse breaches it.
- Retry story is inconsistent: EventBridge "retries 2x" (that is Lambda async behaviour; EventBridge default is up to 24 h / 185 attempts).
- No statement that the CSV is streamed (bounded memory) rather than loaded whole.

---

### Cost — `3/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- Fully serverless and pay-per-use (S3, EventBridge, Lambda, DynamoDB) — near-zero cost at 2 files/day.
- One small DynamoDB item per file; no payload stored, so storage cost is negligible and cost per file is measurable.
- No always-on compute.

---

## If REVISE: what to change

1. **Security** — Scope every role to an ARN: Lambda `s3:GetObject` on `arn:aws:s3:::<bucket>/raw/*`, `dynamodb:UpdateItem` on the one table ARN; QuickSight read-only via a view/Query on that table only. Enable bucket versioning (or Object Lock) and deny `s3:DeleteObject` on `raw/*` for audit. Remove the non-existent "S3 service role".
2. **Scalability** — Key the table by `AIRLINE#<airline_code>` + `DATE#<issue_date>` and record per-file counts under it so re-uploads replace (not double) and the 2 daily files sum correctly; stream the CSV; set Lambda timeout well under the SLA (e.g. 60 s) and correct the retry/DLQ path (SQS DLQ on the EventBridge target).
3. **Observability** (optional, to reach 3) — Take correlation_id from `x-amz-meta-correlation-id` (mint only if absent); log per `docs/LOGGING_CONTRACT.md` with `boundary` and `error_type`; emit metrics for files processed and upload-to-count latency.

**Next iteration prompt addition:**
`Scope every IAM statement to a resource ARN. Keep raw/ files immutable (versioning + deny delete). Key counts by airline_code + issue_date so re-uploads replace, not double. Use x-amz-meta-correlation-id as the correlation_id. Lambda timeout under 60 s. Max 450 words, tables only.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
