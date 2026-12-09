# HITL_REVIEW — m1-arch-options (Option A)

---

**Artefact:** `day1/outputs/m1-arch-options-darshan.md` (Option A only)
**Reviewer:** `darshan`
**Date:** 2026-11-24
**Module:** `M1`
**Lab:** `lab-1`

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                                                                 |
|----------------|-------|---------------------------------------------------------------------------------------------|
| Correctness    | 1     | Fake IAM roles, wrong push/pull labels, redundant aggregator, no store for finance to read  |
| Security       | 2     | No wildcards and counts-only payloads, but role/permission model is invented, no actions    |
| Observability  | 1     | correlation_id derived from filename/requestId, not minted once; no logs, metrics or alarms |
| Scalability    | 1     | Streaming parser + on-demand DynamoDB noted; idempotency on retries not addressed           |
| Cost           | 2     | Serverless pay-per-use fits the workload; no cost-per-file estimate                         |
| **TOTAL**      | 7/15  |                                                                                             |

**Verdict:** REVISE

---

## Per-dimension detail

### Correctness — `1/3`

**Evidence:**
- Hop S3 → EventBridge lists an "S3 service role". None exists; EventBridge delivery is enabled on the bucket notification config.
- Hop DynamoDB → Streams lists a "DynamoDB service role". Streams is a table setting, not a hop with a principal.
- Hop Streams → aggregator Lambda is labelled push; it is pull (Lambda event source mapping polls the stream).
- Hops validator → DynamoDB and aggregator → SNS are labelled "pull (Lambda writes)"; the caller starts the call, so these are push.
- Hop EventBridge → Lambda lists an "eventbridge-invoke-role"; for a Lambda target, permission comes from the function's resource policy (`lambda:InvokeFunction` for `events.amazonaws.com`, scoped to the rule ARN).
- The aggregator Lambda repeats work the validator already did (per-file counts), adding a stream and a Lambda for no gain.
- The dashboard Lambda has no defined sink, so "finance must see" is not actually met.

### Security — `2/3`

**Evidence:**
- No `*` actions or resources stated; payloads after the validator carry counts only, so pnr / ticket_number / fare_amount stay in the source bucket (Must-not respected).
- No named IAM actions or ARN scopes on any hop; two of the roles do not exist (see Correctness).
- No mention of bucket encryption, SNS topic encryption, or `aws:SourceArn` / `aws:SourceAccount` conditions on resource policies.

### Observability — `1/3`

**Evidence:**
- Hop 1/2: correlation_id "contained in filename" / "requestId mapped to filename" — not a single ID minted once per file (should be `x-amz-meta-correlation-id` or minted by the validator).
- "DynamoDB partition key includes correlation_id attribute" is contradictory (partition key vs attribute).
- No structured JSON logging, no EMF metrics (files received, rows rejected, end-to-end latency vs 5-min SLA), no DLQ-depth alarms.

### Scalability — `1/3`

**Evidence:**
- Good: streaming CSV parse (bounded memory), on-demand DynamoDB, hot-partition risk identified with a composite key fix.
- Not addressed: S3/EventBridge are at-least-once and the stream retries with bisect-on-error, so the aggregator can double-count. No idempotency key (e.g. conditional write on `file_id#etag`).
- Risk 2 overstates the threat: a 20 MB / ~50k-row CSV parses in seconds, nowhere near the 15-min limit.

### Cost — `2/3`

**Evidence:**
- All pay-per-use (EventBridge, Lambda, DynamoDB on-demand, SNS); appropriate for a few files per day.
- 3 Lambdas + a stream for a per-file count is more than needed (3 of the 10-function sandbox budget).
- No cost-per-file or cost-per-record estimate.

---

## If REVISE: what to change

1. **Correctness** — Drop DynamoDB Streams and the aggregator Lambda; the validator writes per-file counts to DynamoDB and publishes to SNS. Define where finance reads (DynamoDB summary table keyed `airline_code#issue_date`). Fix push/pull labels and remove the non-existent service roles.
2. **Security** — For every hop name the principal, the exact actions and the ARN: e.g. validator role `s3:GetObject` on `tickets/*`, `dynamodb:PutItem` on the table ARN, `sns:Publish` on the topic ARN; Lambda resource policies with `aws:SourceArn`.
3. **Observability** — Mint correlation_id once per file (object metadata or validator), carry it as a DynamoDB attribute and SNS MessageAttribute; JSON logs with `level, service, correlation_id, message`; EMF metric for upload-to-notify latency; alarm on DLQ depth.
4. **Scalability** — Idempotent writes: conditional `PutItem` on `file_id = <key>#<etag>` so a redelivered event cannot double-count.
5. **Cost** — State cost per file (Lambda GB-s + DynamoDB writes + SNS publish).

**Next iteration prompt addition:** `For every hop, name the IAM principal, the exact IAM actions and the resource ARN; do not invent service roles. Label push when the caller starts the call and pull when the consumer polls. Mint correlation_id once per file and state how each hop carries it. Make every write idempotent and say how. Say where finance reads the result. Use the fewest Lambda functions that meet the requirement.`
