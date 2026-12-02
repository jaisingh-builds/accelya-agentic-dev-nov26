# HITL_REVIEW — processor (service.py + handler.py)

> Copied from `docs/HITL_REVIEW_TEMPLATE.md`. Companion to `day4/reviews/m4-review-shoaib.md` (same evidence, Lab 5 format).

---

**Artefact:** `day4/src/processor/service.py` and `day4/src/processor/handler.py` (with `day4/template.yaml` for the IAM and cost dimensions)
**Reviewer:** `shoaib` (**self-review: the code was written with an AI assistant and the author is the reviewer; a neighbour must repeat this review for it to count as a peer review**)
**Date:** 2026-11-27
**Module:** M4
**Lab:** lab-2, lab-3, lab-4 (service, handler, deploy and prove)

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 3     | Matches the docstring; unit 13/13; 42/42 routed as expected; manifest `42 21 1 1 {format 9, required 2, referential 5, business 3} balanced True` on S3. |
| Security       | 2     | ARN-scoped role, named verbs, `s3:prefix` condition, never writes `raw/`; no secrets. Not 3: PII not classified; managed log policy uses `Resource: *`. |
| Observability  | 2     | Powertools Logger, `correlation_id` on 7 of 7 lines, classified errors; contract CONFORMANT. Not 3: no metrics. |
| Scalability    | 2     | Idempotent by hash; manifest written last. Not 3: whole file in memory, not tested at 10x. |
| Cost           | 2     | Event-driven Lambda, 256 MB, 14-day retention, nothing idle. Not 3: no per-record cost measurement. |
| **TOTAL**      | 11/15 | Below the 12/15 bar, although every dimension is at least 2. |

**Logging contract (from Day 2, mandatory):** `python3 day2/scripts/check_logs.py` over the deployed logs → **CONFORMANT**, 0 violations (`Logging contract v1.1 · 7 application lines checked`).
*A non-conformant artefact scores at most 1 on Observability.* (Not applicable: conformant.)

**Verdict:** **REVISE** (provisional, self-review)

---

## Per-dimension detail

### Correctness — `3/3`

**Anchors:**
- **3** — matches spec + edge cases tested
- **2** — matches spec; happy path only
- **1** — matches spec but missing field or wrong API name
- **0** — doesn't compile / hallucinated APIs

**Evidence:**
- Implements every status in the `process_object` docstring: `processed`, `quarantined`, `already_processed`, `missing`, `ignored`.
- Edge cases have named tests: unreadable bytes, file name with no date, missing key, throttling raises `RecoverableError`, `AccessDenied` re-raised unchanged, same file twice, changed rules reprocess, lineage metadata.
- Real file: 42/42 routed as Day 3 expected; zone files byte-identical to Day 3 (9/9, checked with POSIX keys).
- Caveat: `run_tests.py` shows 22/23. The failing test, `test_zones_are_byte_identical_to_day3`, fails only on Windows (backslash keys and CRLF sidecars), not in the service.

---

### Security — `2/3`

**Anchors:**
- **3** — ARN-scoped IAM + named verbs + Conditions; secrets via env; PII tagged
- **2** — no wildcards; secrets via env; PII not addressed
- **1** — some wildcards present
- **0** — `Action: "*"` / `Resource: "*"` / hardcoded secrets

**Evidence:**
- `GetObject` only on `raw/*` and `manifests/*`; `PutObject` only on `validated/*`, `quarantine/*`, `manifests/*`; `ListBucket` limited by an `s3:prefix` condition; `SendMessage` on the one DLQ ARN. The function can never overwrite `raw/`.
- No secrets, no account ids or bucket names in code; configuration comes from environment variables and the S3 event.
- Bucket: all four Block Public Access settings on, SSE AES-256.
- Not 3: zone files contain row data (PII not classified or tagged). `AWSLambdaBasicExecutionRole` is an AWS-managed policy that uses `Resource: *` for logs, which conflicts with the "no `Resource: *`" rule in `AGENTS.md` if applied strictly. Day 1's TLS-only bucket policy and versioning were not carried over.

---

### Observability — `2/3`

**Anchors:**
- **3** — powertools Logger + correlation_id + EMF + classified errors
- **2** — JSON logs + classified errors; no metrics yet
- **1** — JSON logs only
- **0** — `print` statements / silent `except: pass`

**Evidence:**
- Powertools Logger, shaped to the contract by `log.py`; `inject_lambda_context(clear_state=True)` adds `cold_start` and `memory_limit_mb`.
- `correlation_id` from object metadata or minted (`m4-…` plus a `metadata.missing` WARNING); 7 of 7 application lines carry it.
- Errors classified: `file.retry` (`RecoverableError`, with `error_code`) and `file.failed` (exception class only). No tracebacks, no `logger.exception`, no payload values.
- Not 3: no metrics. EMF is rejected by the contract (the reference architecture uses metric filters instead), and no metric filters exist yet.

---

### Scalability — `2/3`

**Anchors:**
- **3** — idempotent + bounded memory + maintainable + tested at 10× scale
- **2** — idempotent + bounded; maintainability OK
- **1** — idempotent only
- **0** — unbounded memory, non-idempotent, OR over-abstracted

**Evidence:**
- Idempotent: same `source_sha256` + `rules_sha256` + `ref_data_sha256` returns `already_processed` before any write ([service.py:158-161](../src/processor/service.py#L158-L161)); proven live (`d4-002`: 11 objects before and after, manifest unchanged).
- Crash-safe order: zones first, manifest last.
- Maintainable: plain functions, no speculative abstraction, rule engine kept separate in `validator.py`.
- Not 3: the whole object is read into memory (`body.read()`, decode, rows, a dict per row) with no size guard, and nothing was tested above 42 rows (peak 95 MB of 256 MB for 42 rows). A file of ~100,000 records is untested.

---

### Cost — `2/3`

**Anchors:**
- **3** — workload-appropriate service + sampled where applicable + cost-per-record measurable
- **2** — workload-appropriate service; no sampling discipline
- **1** — workload-appropriate; cost not considered
- **0** — wrong service for the workload

**Evidence:**
- Event-driven Lambda for a per-file batch job: pay per file, nothing idle; 256 MB, 60 s timeout.
- Log retention set deliberately to 14 days (before: never expire; after: 14).
- The stack and bucket were deleted at the end of the lab (no left-overs).
- Not 3: no cost-per-record measurement (billed 1,216 ms for one 42-record cold run) and no sampling.

---

## If REVISE: what to change

1. **Scalability** — stream the CSV or reject objects above a size limit set in config, and add a test with a generated file about 10x larger. Making this change alone raises the total to 12/15 and clears the bar.
2. **Security** — decide whether the zone files hold PII and tag or classify the bucket; if `AGENTS.md`'s "no `Resource: *`" applies to managed policies, replace the managed logging policy with one scoped to this log group. Consider restoring versioning and a TLS-only bucket policy from Day 1.
3. **Observability** — add CloudWatch metric filters (not EMF) for `file.quarantined`, `file.retry` and `file.failed`, with an alarm on the DLQ.

**Next iteration prompt addition:** "Process the file without loading all rows at once, or reject objects above a size limit read from the config. Keep every output byte-identical to Day 3's `classify.py --zones` and keep the manifest as the last write."

---

*Pass bar: ≥12/15 AND every dim ≥2.*
