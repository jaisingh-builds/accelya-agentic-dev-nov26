# M4 peer review - dc reviews dc

> Self-review (reviewer and author are the same learner). Branch `feature/my-branch-deepak-day4`,
> stack `accelya-m4-dc` in the standard sandbox, reviewed 2026-11-27.

Use `docs/HITL_REVIEW_TEMPLATE.md` for the 5-dimension score. Paste the evidence below.

## Evidence (paste the output, don't summarise it)

| Check | Command | Result |
|---|---|---|
| Tests | `python3 day4/tests/run_tests.py` | **22/23, structure OK** - structure 13/13, unit 13/13, logging 6/6, functional 3/4. The one failure is `test_zones_are_byte_identical_to_day3: KeyError: (..., 'validated\\business_date=2026-11-25\\...')` - the test builds S3 keys with `str(Path)`, which gives backslashes on Windows. Re-run with `as_posix()`: 5/5 zone CSVs byte-identical; 4/4 sidecars differ only by CRLF from Day 3's `write_text` on Windows |
| Logging contract (deployed) | `aws logs tail $LG --since 30m --format short \| python3 day2/scripts/check_logs.py -` | `Logging contract v1.1 · 12 application lines checked` / **CONFORMANT** |
| correlation_id on every line | `aws logs tail $LG --since 30m --format short \| grep -c '"correlation_id"'` vs total lines | **12 of 12** |
| Retention | `aws logs describe-log-groups --log-group-name-prefix $LG --query 'logGroups[0].retentionInDays'` | **14 days** |
| Manifest | `aws s3 cp s3://$B/manifests/business_date=2026-11-25/ticket_issue_AI_2026-11-25.csv.manifest.json -` | `42 21 1 1 {'format': 9, 'required': 2, 'referential': 5, 'business': 3}` · **balanced: True** |

Also seen in the deployed run:
- Same file again (`dc-d4-002`): `file.received` → `file.already_processed`, no writes.
- Resend file without metadata: `metadata.missing` (WARNING, minted `m4-7bae70f1-572`) → `file.quarantined`, whole file in `quarantine/schema/`.

## Read the code (one line each)

1. **Transient vs bad record:** a transient S3 error (`SlowDown`, 5xx) is turned into `RecoverableError` in `_call` (`service.py:191`). The handler logs `file.retry` and re-raises, so Lambda retries twice and then sends the event to the DLQ. A bad record never raises: `classify` routes it to `quarantine/<reason>/` with a sidecar (`service.py:155-165`). Yes, these are different paths, as intended.
2. **Log call:** `logger.info("zone.written", extra={"boundary", "bucket", "key": folder + name, "record_count"})` (`service.py:166`). No payload field. The only value derived from input is `key`, the file name (`ticket_issue_AI_2026-11-25.csv`), which is an identifier, not record content. Risk: if an agency ever puts a PNR in a file name, it would reach the logs.
3. **No-op on a second run:** the manifest is written last (`service.py:174`). On the next run, `service.py:99` compares the stored manifest's `source_sha256` + `rules_sha256` + `ref_data_sha256` with the current values. If all three match, the function returns `already_processed` before any `put_object`.
4. **Change before production:** replace `AWSLambdaBasicExecutionRole`, which grants `logs:*` on `Resource: "*"` and breaks the AGENTS.md "never `Resource: *`" rule, with an inline policy scoped to `ProcessorLogGroup`. Also add a TLS-only bucket policy and a DLQ alarm, so a failed file isn't left unseen in the DLQ for 4 days.

## HITL score (docs/HITL_REVIEW_TEMPLATE.md)

| Dimension | Score | Why |
|---|---|---|
| Observability | 3 | contract-conformant, correlation_id on 12/12 lines, error_type on ERROR, retention 14 days; no DLQ alarm yet |
| Cost | 2 | rules loaded once per container; 256 MB / 60 s; but every `ObjectCreated` under `raw/` (including zero-byte folder markers) invokes the function, with no `.csv` suffix filter |
| Scalability | 2 | the whole file is read into memory. That's fine at 42 rows, but at ~100,000 rows with 256 MB and 60 s it's untested |
| Correctness | 3 | 42/42 routed, balanced, idempotent, rules-change reprocesses. One flaw: for an `unreadable`/`filename` whole-file quarantine the manifest says `rows_in: 0` but `quarantined: {reason: 1}`, yet `balanced: true` |
| Security | 2 | least-privilege S3 by prefix, never writes `raw/`, no payload in logs; but logs permission on `Resource: *`, no TLS-only bucket policy, SSE-S3 not KMS |
| **Total** | **12/15** | every dimension ≥ 2 |

## Verdict
**PASS** (12/15, every dimension ≥ 2, logging contract CONFORMANT).

**Most important fix:** scope the Lambda's logging permissions to `ProcessorLogGroup` instead of `AWSLambdaBasicExecutionRole` (`Resource: "*"`). It's the one finding that breaks a written repository rule (AGENTS.md IAM). Next: add a DLQ alarm, and make the whole-file manifest count balance honestly (`rows_in` = `quarantined`).
