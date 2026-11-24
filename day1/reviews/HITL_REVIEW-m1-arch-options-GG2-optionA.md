# HITL_REVIEW — m1-arch-options-GG2 (Option A)

> Draft scores prepared with Claude for the human reviewer. The reviewer confirms or changes every score before this counts.

---

**Artefact:** `day1/outputs/m1-arch-options-GG2.md` — **Option A** (S3 → Lambda → DynamoDB → DynamoDB Streams → Lambda → SNS, + QuickSight)
**Reviewer:** `GG`
**Date:** 2026-11-24
**Module:** `M1`
**Lab:** `lab-1`

**Requirement under review:** every daily `ticket_issue_<airline_code>_<date>.csv` upload → finance sees ticket count per airline within 5 minutes; file kept unchanged for audit; serverless only; never log `fare_amount` or PNR lists; ≤ 10 Lambda functions, no public buckets.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 1     | Core count→notify path is valid, but Hop 5 (QuickSight queries DynamoDB with SQL `today()`) is not a native integration, and the audit "file unchanged" requirement is never addressed. |
| Security       | 2     | Named actions per role, no `*`, and no PNR/`fare_amount` in any payload; but no resource ARNs, no Conditions, and nothing on bucket protection or data classification. |
| Observability  | 1     | `correlation_id` travels Lambda → DynamoDB → Stream → SNS, but it ignores the uploader's `x-amz-meta-correlation-id` and has no JSON log contract, error classes or metrics. |
| Scalability    | 1     | Item keyed `airline_code`+`date` is idempotent as written, but Risk 1's fix adds an upload timestamp to the key, so S3 at-least-once delivery would double-count. |
| Cost           | 1     | Lambda + on-demand DynamoDB + SNS fit 1 file/airline/day; QuickSight (per-user licence, likely not in the sandbox) is heavy for a count, and cost is never discussed. |
| **TOTAL**      | 6/15  |                                                      |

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
- Hops 1–4 are buildable and meet the "count per airline, notify finance" requirement: S3 event → parser Lambda → `PutItem` → stream-triggered notifier → `sns:Publish`.
- Hop 5 is not real as written: QuickSight has no native DynamoDB data source (it needs Athena + the DynamoDB connector, or an S3 export), and `SELECT … WHERE date >= today()` is not a DynamoDB query. This is close to the **0** anchor (hallucinated integration). It stays at **1** only because Hops 1–4 can meet the requirement without QuickSight.
- "File kept unchanged for audit" (a **Must**) is never addressed: no S3 Versioning, Object Lock, or separate read-only `raw/` zone.
- The example key `ticket_issue_AA_20240115.csv` doesn't match our convention `ticket_issue_<AIRLINE>_<YYYY-MM-DD>.csv`, which `_TICKET_FILE` in `day1/src/ingest/app.py` uses to pull out `airline_code`.
- Failure-path wording is imprecise:
  - Hop 1: the "Lambda DLQ" needs an explicit on-failure destination; M1 has none today (see `docs/service-boundary-6q.md`).
  - Hop 2: "after 3 attempts → DLQ" mixes up the SDK's retries with Lambda's async retries.
  - Hop 3: "→ DLQ after 24h" should be an on-failure destination plus `MaximumRetryAttempts`.
- Edge cases (empty file, malformed rows, non-CSV keys, a re-upload) are not covered.

---

### Security — `2/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- Each hop names its actions (`s3:GetObject`, `dynamodb:PutItem`, `dynamodb:GetRecords`/`GetShardIterator`, `sns:Publish`), and the parser and notifier have separate roles. No `Action: "*"` anywhere.
- Resources are described ("on landing bucket", "on aggregation table") but never given as ARNs. The QuickSight role's `dynamodb:Scan`/`Query` has no resource at all, so an implementer could fill in `*`.
- No Conditions (e.g. `aws:SourceArn`/`aws:SourceAccount` on the S3 → Lambda invoke permission), no encryption, no bucket policy blocking public access.
- PII handling is implicit, not stated: no payload carries `pnr`, `ticket_number` or `fare_amount`, which is good. Nothing tags the CSV as containing PII or says the ticket data must not leave `raw/`.
- The SNS message includes a `dashboard_url`. Fine, but finance subscribers then need QuickSight access, which isn't designed.

---

### Observability — `1/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- Good: `correlation_id` is stored on the DynamoDB item, read back from the stream's `NewImage`, and sent as an SNS message attribute, so it survives three hops.
- Hop 1 always mints a new UUID and drops the uploader's `x-amz-meta-correlation-id`. Our ingest Lambda already honours that header (`_correlation_id()` in `app.py`).
- No logging contract (one JSON object per line with `level`, `service`, `correlation_id`, `message`), and no rule against logging file contents.
- No error classes: a read failure that should be retried isn't separated from an unparseable file that shouldn't, the way the current ingest code separates `file.read_failed` and `file.unparseable`.
- No metrics: a per-airline `record_count` metric (EMF) would itself meet "finance sees the count within 5 minutes". Hop 5 has no correlation ID ("not used").

---

### Scalability — `1/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- As written, the item keyed `airline_code` + `date` makes `PutItem` an idempotent overwrite, so a duplicate S3 event is harmless.
- Risk 1's fix (`airline_code#date#file_upload_timestamp`) breaks that: a redelivered event or a corrected re-upload creates a second item, and the notifier sends finance a second count.
- The "hot partition" risk doesn't fit this workload: 1 write per airline per day is far below any partition limit. The design worries about a load it doesn't have and misses the real problem (duplicates).
- Memory is not addressed. The parser should stream the 2 MB file row by row, as `_count_records()` does, not load it whole.
- 7 services and 2 Lambdas for a single count is more than this needs. It fits the 10-Lambda limit, but it's extra to maintain.

---

### Cost — `1/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- Lambda, DynamoDB on-demand, DynamoDB Streams and SNS suit roughly one small file per airline per day, and cost close to nothing at this volume.
- QuickSight is the expensive, ill-fitting part: per-author/reader licences plus SPICE, a 5-minute refresh schedule, and probably not available in the Pluralsight sandbox. That's heavy for showing one number per airline.
- Cost is not discussed anywhere in Option A, and there's no way to measure cost per file.
- Kept at **1**, not **0**, because the core services are appropriate; only the dashboard layer is the wrong tool.

---

## If REVISE: what to change

1. **Correctness** — Drop Hop 5 (QuickSight → DynamoDB). Show counts with SNS (already in the design) plus a CloudWatch dashboard on a per-airline metric. Add S3 Versioning (or Object Lock in governance mode) on `raw/` to meet "file kept unchanged for audit". Use the real key format `ticket_issue_<AIRLINE>_<YYYY-MM-DD>.csv`.
2. **Security** — Give every hop's role an exact ARN (`arn:aws:s3:::accelya-m1-<learner>-<acct>/raw/*`, the table ARN, the stream ARN, the topic ARN). Add `aws:SourceArn`/`aws:SourceAccount` to the S3 → Lambda invoke permission. State that `pnr`, `ticket_number` and `fare_amount` never leave the parser.
3. **Observability** — Use `x-amz-meta-correlation-id` when present and mint one only otherwise. Adopt the one-JSON-object-per-line log contract. Separate `file.read_failed` (retry) from `file.unparseable` (no retry). Emit an EMF `record_count` metric with an `airline_code` dimension.
4. **Scalability** — Keep the idempotent key `airline_code` + `settlement_date` (or add the S3 object `versionId` and use a conditional write) and remove Risk 1's timestamp key. Stream the CSV row by row.
5. **Cost** — Replace QuickSight with a CloudWatch dashboard or the SNS message alone, and add a line estimating cost per file (Lambda GB-seconds + one DynamoDB write + one SNS publish).

**Next iteration prompt addition:**
`Use only services available in the Pluralsight AWS sandbox; no QuickSight. Name an exact resource ARN for every IAM action using the prefix accelya-m1-<learner>-. Keep the raw file immutable (S3 Versioning or Object Lock) and say how. Take correlation_id from x-amz-meta-correlation-id if present, else mint it. Writes must be idempotent under S3 at-least-once delivery; say which key makes them so. Separate retryable from non-retryable errors. Give an estimated cost per file. File names follow ticket_issue_<AIRLINE>_<YYYY-MM-DD>.csv.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
