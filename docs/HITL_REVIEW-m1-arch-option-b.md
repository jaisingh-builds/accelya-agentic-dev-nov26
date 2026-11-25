# HITL_REVIEW — m1-arch-option-b

> **Draft prepared by Claude Code.** A human reviewer must check every score and the evidence, then sign below. Nothing is merged on this draft alone.

---

**Artefact:** `day1/outputs/m1-arch-options-dc.md` — *Option B: Buffered count to a DynamoDB settlement summary*
**Reviewer:** `<your-github-handle>`
**Date:** 2026-11-24
**Module:** `M1`
**Lab:** `lab-1`

**Design under review:** S3 (`raw/`) -> SQS -> Lambda `ingest` -> S3 (GetObject) -> DynamoDB `accelya-m1-dc-ticket-counts`

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 1     | Counts per `airline_code` are stored, but no read path for finance is defined, so "finance must see" is not met |
| Security       | 2     | Named actions on ARN-scoped resources, no wildcards, no secrets; PII handling (encryption at rest, tags) not addressed |
| Observability  | 2     | `correlation_id` on every hop, classified errors, DLQ; no metrics and no alarm on DLQ depth |
| Scalability    | 2     | Idempotent via conditional write, SQS absorbs bursts; streaming row count not stated, not tested at 10× |
| Cost           | 2     | Serverless pay-per-use fits ~3 files/day; no cost-per-record measure, no sampling |
| **TOTAL**      | 9/15  | Correctness below 2 and total below 12 |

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
- ✔ Real APIs and features: S3 -> SQS notification, SQS event source mapping, `UpdateItem` with `ADD`, partial batch failure.
- ✔ Keeps `raw/` unchanged; counts per `airline_code` + `settlement_date`.
- ✘ **Missing piece of the requirement:** the business line is "finance must *see* how many tickets arrived". Option B writes to DynamoDB but only says finance "needs a reader (report, Athena or a small API)" — the view is not designed.
- ✘ `settlement_date` source is undefined: from the file name date, or from `issue_date` inside the rows? A file with rows from two days would be counted under one date.
- ✘ 5-minute target not shown: no end-to-end latency budget (SQS batch window + Lambda + DynamoDB).

---

### Security — `2/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- ✔ Every hop names actions on one resource: `sqs:SendMessage` from this bucket ARN only, `s3:GetObject` on `raw/*`, `dynamodb:UpdateItem` on this table ARN only.
- ✔ No secrets in the design; config via environment.
- ✘ Queue policy should also pin `aws:SourceAccount` (confused-deputy protection) — not stated.
- ✘ PII not addressed: files hold PNRs and `fare_amount`, but no SSE-KMS on SQS/DynamoDB, and no `data-classification` tags on bucket, queue or table.
- ✘ Ingest role logging policy not specified — must not fall back to `AWSLambdaBasicExecutionRole` (`Resource: "*"`).

---

### Observability — `2/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- ✔ `correlation_id` defined for every hop, carried as an SQS message attribute into the DLQ and stored as `last_correlation_id` in DynamoDB.
- ✔ Errors are classified (ERROR log per boundary, DLQ after 3 receives).
- ✘ No EMF metric (e.g. `TicketsIssued` by `airline_code`) and no Powertools Logger.
- ✘ No alarm on DLQ `ApproximateNumberOfMessagesVisible` — a failed file would sit unnoticed and finance would see a low count.

---

### Scalability — `2/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- ✔ Idempotent: conditional write on the object key stops a re-sent file being counted twice.
- ✔ SQS buffers bursts; batches of up to 10 messages; partial batch failure avoids reprocessing good messages.
- ✔ Maintainable: one Lambda, one queue, one table — no extra layers.
- ~ Bounded memory assumed (current ingest code streams with `iter_lines()`), but the design does not say so.
- ✘ Not tested at 10× (30+ files/day or larger files); `files` string set per item has a 400 KB item limit — fine at one file per airline per day, must be revisited if agencies send many files.

---

### Cost — `2/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- ✔ Workload-appropriate: SQS, Lambda and DynamoDB (on-demand) are pay-per-use; near zero at ~3 small files/day. 1 Lambda of the 10 allowed.
- ✘ No cost-per-record measure (no `row_count` metric to divide cost by).
- ✘ No sampling: the current ingest Lambda runs the reader-role probe on every file — should be removed or sampled in this design.

---

## If REVISE: what to change

1. **Correctness** — Define the finance read path (e.g. a CloudWatch dashboard fed by an EMF metric, or an Athena/API view over the table), state that `settlement_date` comes from the file name, and add a latency budget showing upload-to-visible is under 5 minutes.
2. **Security** — Add `aws:SourceAccount` to the queue policy, SSE-KMS on SQS and DynamoDB, `data-classification: highly-confidential` tags on bucket/queue/table, and a log policy scoped to the ingest log group.
3. **Observability** — Emit an EMF metric `TicketsIssued` (dimension `airline_code`) and alarm on DLQ depth > 0.
4. **Scalability** — State streaming row count with bounded memory and add a 10× load test (30 files, and one 10 MB file).
5. **Cost** — Use the `TicketsIssued` metric to report cost per ticket; drop the reader-role probe from the production path.

Fixing items 1–3 lifts Correctness to 2, Security to 3 and Observability to 3: **12/15, every dim ≥2 → PASS**.

**Next iteration prompt addition:** `For Option B also: (a) define how finance views the counts within 5 minutes and show the latency budget; (b) state where settlement_date comes from; (c) add SSE-KMS, aws:SourceAccount on the queue policy and data-classification tags; (d) emit an EMF metric TicketsIssued per airline_code and an alarm on DLQ depth.`

---

**Human reviewer sign-off:** ☐ scores checked ☐ evidence checked — name: `________` date: `________`

*Pass bar: ≥12/15 AND every dim ≥2.*
