# M4 peer review - darshan reviews darshan (self-review of `day4-darshan`)

> The lab asks for a review of a **neighbour's** branch. This is a self-review of `day4-darshan`; the code under
> review (`service.py`, `handler.py`) was AI-generated, so it still needs a human reviewer before merge (AGENTS.md).

**Artefact:** `day4/src/processor/service.py`, `day4/src/processor/handler.py`, `day4/template.yaml`,
`day4/src/processor/rules/validation_rules.json` (branch `day4-darshan`, commits `0a447e9`, `ee3791f`)
**Reviewer:** `darshan` · **Date:** 2026-11-27 · **Module:** `M4` · **Lab:** `lab-5`
**Deployed to:** AI sandbox `339713110522`, us-east-1, stack `accelya-m4-darshan` (the standard sandbox profile `accelya` had invalid keys).

## Evidence (paste the output, don't summarise it)

| Check | Command | Result |
|---|---|---|
| Tests | `python3 day4/tests/run_tests.py` | **22/23, structure OK** - the 1 failure is `test_zones_are_byte_identical_to_day3: KeyError: ('accelya-m4-test-111111111111', 'quarantine\\business\\...')` (Windows only, see Correctness) |
| Logging contract (deployed) | `aws logs tail $LG --since 60m --format short \| python3 day2/scripts/check_logs.py -` | `Logging contract v1.1 · 16 application lines checked` → **CONFORMANT** |
| correlation_id on every line | `grep -c '"correlation_id"'` vs total lines | **16 of 16** application lines (29 lines in total; the other 13 are Lambda `START`/`END`/`REPORT`/`INIT_START` platform lines) |
| Retention | `aws logs describe-log-groups --log-group-name-prefix $LG --query 'logGroups[0].retentionInDays'` | **14** days (was `null` = never expire before the template change) |
| Manifest | `aws s3 cp s3://$B/manifests/business_date=2026-11-25/ticket_issue_AI_2026-11-25.csv.manifest.json -` | `rows_in 42, validated 21, flagged 1, duplicates 1, quarantined {format 9, required 2, referential 5, business 3}`, **balanced: True** |
| DLQ | `aws sqs get-queue-attributes ... ApproximateNumberOfMessages` | **0** |
| Runtime | `REPORT` lines | 157-668 ms, **Max Memory Used 95 MB** of 256 MB |

Deployed behaviour (from the logs):
- `darshan-d4-001`: `file.received` → 5× `zone.written` → `file.processed`
- `darshan-d4-002` (same file): `file.received` → `file.already_processed` (nothing written)
- resend file, no metadata: `metadata.missing` (WARNING, minted `m4-8ae3b417-1e3`) → `file.received` → `zone.written` → `file.quarantined` (`quarantine/schema/`)
- same 42-record file, no metadata: minted `m4-9eed10da-e7b` → `file.already_processed`; manifest `LastModified` unchanged (07:31:00)
- Zone files written by the Lambda vs Day 3 `classify.py --zones`: 5/5 CSVs **byte-identical**; 4 sidecars identical apart from the
  CRLF line endings Day 3's `Path.write_text` produces on Windows.

## Read the code (one line each)

1. **Transient vs bad record.** A transient S3 error (`SlowDown`, 5xx) becomes `RecoverableError` in `service._raise` → handler logs ERROR `file.retry` and re-raises → Lambda retries twice → DLQ. A bad record never raises: `classify()` routes it to `quarantine/<reason>/` with a sidecar. Different paths - yes.
2. **Payload in a log call?** `logger.info("file.received", extra={"bucket": bucket, "key": key, "bytes": size})` - `key` is an object name (`raw/ticket_issue_AI_2026-11-25.csv`), an identifier, not a row value. No field value is ever passed to the logger. Risk: a key containing a space or `+` would break the contract's `key` pattern (`^[A-Za-z0-9/_.=-]{1,256}$`) - a conformance, not a PII, problem.
3. **What makes a re-run a no-op?** `service.py` lines 93-96: the stored manifest's `(source_sha256, rules_sha256, ref_data_sha256)` equals the current one → `file.already_processed`, return before any `put_object`. It works because the manifest is written **last** (line 153).
4. **One change before production:** on reprocessing (rules changed), delete the previous run's zone objects for that file, or write each run under a run id. Today only zones that still have rows are rewritten, so a reason that disappears leaves a stale `quarantine/<old-reason>/` file that the manifest no longer counts.

---

## The score (0–3 per dim · PASS = ≥12/15 AND every dim ≥2)

| Dim            | Score | Evidence (one line per dim) |
|----------------|-------|-----------------------------|
| Correctness    | 2     | 42/42 deployed + 13/13 unit edge cases; but stale zones survive a reprocess, and a whole-file `unreadable` file records `rows_in 0` |
| Security       | 1     | Own S3 policy is ARN- and prefix-scoped; but `AWSLambdaBasicExecutionRole` grants `logs:*` actions on `"Resource": "*"` |
| Observability  | 2     | Powertools + correlation_id 16/16 + CONFORMANT + `error_type` on errors; no metrics or alarms (DLQ depth, quarantine rate) |
| Scalability    | 2     | Idempotent (hash triple, manifest last), 95 MB used; but whole object read into memory with no size guard; not tested at 10× |
| Cost           | 2     | One Lambda per file, 256 MB, ~200 ms, 14-day retention; no cost per file measured |
| **TOTAL**      | **9/15** | |

**Logging contract (mandatory):** `aws logs tail ... | python3 day2/scripts/check_logs.py -` → **CONFORMANT** (16 lines)

**Verdict:** **REVISE** - 9/15 and Security < 2.
**Single most important fix:** replace the `AWSLambdaBasicExecutionRole` managed policy with an inline policy scoped to the function's own log group ARN.

---

## Per-dimension detail

### Correctness — `2/3`
- Spec met on real data: deployed manifest `42 / 21 / 1 / 1 / 19`, balanced; every status (`processed`, `already_processed`, `quarantined`, `missing`, `ignored`) covered by a unit test; throttling → `RecoverableError`, `AccessDenied` re-raised unchanged.
- **Stale zones after reprocessing** (`service.py` lines 133-146): when rules change, only zones with rows are rewritten. Example: if a rule change empties `quarantine/business/`, the old file stays, so S3 contents no longer match the manifest.
- **Whole-file `unreadable` / `empty`** (line 123): `rows_in` is `len(records)` = 0 and `quarantined {"unreadable": 0}`, so the manifest says "balanced" while a whole file was rejected. Counting raw lines (or recording `rows_in: null` + `bytes`) would be honest.
- The one failing local test is a Windows artefact of the test (backslash keys from `Path.relative_to`; CRLF from `write_text`). Proven equal on Lambda/Linux (see Evidence) - report to the trainer, don't edit the test.

### Security — `1/3`
- Good: S3 actions named and scoped (`GetObject` on `raw/*` + `manifests/*`; `PutObject` only on `validated/*`, `quarantine/*`, `manifests/*`, never `raw/`); `ListBucket` with an `s3:prefix` Condition; S3 → Lambda permission has `AWS:SourceAccount`; bucket blocks public access, SSE-S3; DLQ SSE; no secrets, no hard-coded account/region (`check_structure.py` 13/13).
- **Wildcard:** `AWSLambdaBasicExecutionRole` = `{"Action":["logs:CreateLogGroup","logs:CreateLogStream","logs:PutLogEvents"],"Resource":"*"}` (read from IAM in the sandbox). AGENTS.md: never `"Resource": "*"`. The log group is created by the template, so `logs:CreateLogGroup` is not even needed.
- Not addressed: bucket policy denying non-TLS (`aws:SecureTransport`), versioning on `raw/` (the source of truth).

### Observability — `2/3`
- Powertools Logger shaped by `log.py`; `inject_lambda_context(clear_state=True)`; `set_correlation_id` before the first line of each record; minted `m4-<request id>` + WARNING when metadata is missing; ERROR lines carry `error_type` (and `error_code` on retry), never a traceback.
- Missing for a 3: metrics and alarms - quarantine rate per file, `file.retry` count, **DLQ depth > 0 alarm** (a DLQ nobody watches is silent loss).

### Scalability — `2/3`
- Idempotent: `(source_sha256, rules_sha256, ref_data_sha256)` compared against the manifest, which is written last, so a crash mid-file is safely retried.
- Memory: the whole object is read, decoded and parsed twice (`DictReader` + `reader`), so memory is ~4× file size. 95 MB for a 2.9 KB file is mostly runtime; a large batch file would hit the 256 MB limit with no clear error. Add a size check on `ContentLength` (quarantine `too_large`), or stream.
- Not tested at 10× volume or file size.

### Cost — `2/3`
- Serverless, pay per file: ~0.2 s × 256 MB per file; logs kept 14 days instead of forever; no Bedrock on this path.
- No cost-per-file figure recorded, and `REPORT` lines are not turned into a metric.

---

## If REVISE: what to change

1. **Security** — In `template.yaml`, remove `ManagedPolicyArns: AWSLambdaBasicExecutionRole` and add to the `zones` policy:
   `logs:CreateLogStream`, `logs:PutLogEvents` on `!Sub 'arn:aws:logs:${AWS::Region}:${AWS::AccountId}:log-group:/aws/lambda/accelya-m4-${LearnerId}-processor:*'`.
2. **Correctness** — On reprocess, delete the previous zone keys listed in the stored manifest before writing (add `zones: [keys]` to the manifest); record raw line count for whole-file quarantines.
3. **Observability** — CloudWatch alarm on `ApproximateNumberOfMessagesVisible > 0` for the DLQ; metric filter on `file.quarantined` and `file.retry`.
4. **Scalability** — Reject files above a configured size (`MAX_BYTES` env var in `config.py`) to `quarantine/too_large/`.
5. **Cost** — Record cost per file from `REPORT` (billed ms × GB) in the review evidence.

**Next iteration prompt addition:** `Never use AWS managed policies with Resource "*"; scope log permissions to the function's log group ARN. On reprocessing a file, remove the zone objects the previous manifest listed. Guard input size with a configured maximum and quarantine larger files. Add a DLQ-depth alarm.`

---

*Pass bar: ≥12/15 AND every dim ≥2.*
