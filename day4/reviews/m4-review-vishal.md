# M4 peer review - AI-assisted self-review (Claude) of vishal

> Pre-review before the Lab 5 peer review. It does not replace the human neighbour review (AGENTS.md: changes need a human review).

**Artefacts:** `day4/src/processor/service.py`, `day4/src/processor/handler.py`, `day4/src/processor/rules/validation_rules.json`, `day4/template.yaml`
**Reviewer:** Claude (AI-assisted) for `vishal` · **Date:** 2026-11-27 · **Module:** M4 · **Lab:** 4 (deployed)

## Evidence (paste the output, don't summarise it)

| Check | Command | Result |
|---|---|---|
| Tests | `python3 day4/tests/run_tests.py` | **23/23, structure OK** (structure 13/13 · unit 13/13 · logging 6/6 · functional 4/4) |
| Logging contract (deployed) | `aws logs tail $LG --since 30m --format short \| python3 day2/scripts/check_logs.py -` | **CONFORMANT** (`Logging contract v1.1 · 12 application lines checked`) |
| correlation_id on every line | `aws logs tail $LG --since 30m --format short \| grep -c '"correlation_id"'` vs total lines | **12 of 12** |
| Retention | `aws logs describe-log-groups --log-group-name-prefix $LG --query 'logGroups[0].retentionInDays'` | **14 days** |
| Manifest | `aws s3 cp s3://$B/manifests/business_date=2026-11-25/ticket_issue_AI_2026-11-25.csv.manifest.json -` | **balanced: true** |

```
$ python day4/tests/run_tests.py
  PASS  structure   structure: 13/13 checks pass
  PASS  unit        13/13
  PASS  logging     6/6
  PASS  functional  4/4

Day 4: 23/23 tests pass, structure OK  ->  READY TO DEPLOY

$ awsr logs tail $LG --since 30m --format short | python day2/scripts/check_logs.py -
Logging contract v1.1  ·  12 application lines checked

CONFORMANT

$ awsr logs tail $LG --since 30m --format short | grep -c '"correlation_id"'
12

$ awsr logs describe-log-groups --log-group-name-prefix $LG --query 'logGroups[0].retentionInDays'
14

$ aws s3 cp s3://$B/manifests/business_date=2026-11-25/ticket_issue_AI_2026-11-25.csv.manifest.json -
{
 "source_key": "raw/ticket_issue_AI_2026-11-25.csv",
 "source_sha256": "38dbf39b9b1b224cff0c5e534ecdaf702c189e22bcb72d256abc4d92e19e0d00",
 "business_date": "2026-11-25",
 "correlation_id": "vishal-d4-001",
 "rules_sha256": "21420f7efd709a8f",
 "ref_data_sha256": "fde83baa44c69ccb",
 "rows_in": 42,
 "file_route": "accepted",
 "validated": 21,
 "flagged": 1,
 "duplicates": 1,
 "quarantined": {
  "format": 9,
  "required": 2,
  "referential": 5,
  "business": 3
 },
 "balanced": true
}
```

## Read the code (one line each)

1. **Transient vs bad record:** a transient S3 error (`SlowDown`, 5xx) becomes `RecoverableError` in `_call` (service.py:194), is logged ERROR `file.retry` (handler.py:93) and re-raised → 2 async retries → DLQ; a bad record is routed by `classify()` to `quarantine/<reason>/` + sidecar and the function returns normally (no raise, no retry) - yes, two different paths.
2. **Payload in a log call?** `zone.written` (service.py:173) logs `key`, `record_count`, `boundary` - the key is the object path (`quarantine/format/business_date=2026-11-25/ticket_issue_AI_2026-11-25.csv`), built from the file name, not from a row, so no payload field; residual risk: the key is uploader-controlled, so a file named after a PNR would leak it (contract regex checks shape, not meaning).
3. **Second run is a no-op:** service.py:97-101 - the stored manifest's `(source_sha256, rules_sha256, ref_data_sha256)` equals the current one → `already_processed`, nothing written; correct because the manifest is put LAST (service.py:181). Proven live: `vishal-d4-002` logged only `file.received` → `file.already_processed`.
4. **Change before production:** `_is_missing` (service.py:198) treats *any* 404 as "missing", so a `NoSuchBucket` event (misrouted or forged, seen live with bucket `accelya-m4-vishal-not-mine`) is logged as WARNING and silently dropped instead of reaching the DLQ - match `NoSuchKey` only, so a config error surfaces for a human.

## HITL score (docs/HITL_REVIEW_TEMPLATE.md · PASS = ≥12/15 AND every dim ≥2)

| Dim | Score | Evidence (one line per dim) |
|---|---|---|
| Correctness | 3 | 23/23 incl. edge cases (unreadable, no date, schema, missing, throttling, AccessDenied, idempotency, rules change); 42/42 routed, zones byte-identical to Day 3; live manifest balanced 42 = 21+1+1+19 |
| Security | 1 | Inline policy is ARN-scoped with named verbs and a `s3:prefix` Condition, no write to `raw/`; **but** `AWSLambdaBasicExecutionRole` (template.yaml:59) grants `logs:CreateLogGroup/CreateLogStream/PutLogEvents` on `Resource: "*"`; PII not tagged |
| Observability | 2 | Powertools Logger + correlation_id on 12/12 lines + classified errors (`file.retry` vs `file.failed`, WARNING for data, ERROR for system); CONFORMANT; no EMF metrics |
| Scalability | 2 | Idempotent (manifest hash triple, written last); rules cached per container; whole object read into memory (`.read()`, service.py:82) - fine for 3 KB at 256 MB, not tested at 10× |
| Cost | 2 | Lambda + S3 fits a small batch workload; 256 MB used 95 MB max; DEBUG off by default; retention 14 d; cost-per-record not measured (no EMF / no billed-ms per record) |
| **TOTAL** | **10/15** | |

**Logging contract (mandatory):** `check_logs.py` → **CONFORMANT** (12 lines, 0 violations)

## Verdict

**REVISE** - 10/15 and Security < 2.

**Single most important fix:** replace `AWSLambdaBasicExecutionRole` with a scoped statement - the stack already creates the log group, so the role only needs
```yaml
- Effect: Allow
  Action: [logs:CreateLogStream, logs:PutLogEvents]
  Resource: !Sub '${ProcessorLogGroup.Arn}'   # Arn ends in :* - covers its streams
```
(Day 1's template already does this.) That alone lifts Security to 2 → 11/15; still below the 12 bar.

## What to change (in order)

1. **Security** - drop the managed policy for the scoped logs statement above. → Security 2.
2. **Correctness / Ops** - `_is_missing`: match `NoSuchKey` only, so `NoSuchBucket` and other 404s propagate to the DLQ; add a unit test for it.
3. **Observability** - emit EMF metrics (`records_in`, `records_quarantined`, `files_processed`) with Powertools `Metrics`; that makes cost-per-record measurable too. → Observability 3, Cost 3 → 13/15 PASS.
4. **Scalability (later)** - stream the body instead of `.read()` and run once with a 10× file to record duration and memory.

**Next iteration prompt addition:** "IAM: no AWS managed policies - name each action on the log group ARN. Treat only `NoSuchKey` as missing; every other 404 propagates. Add Powertools Metrics (EMF) for records_in, quarantined and files_processed, namespace `accelya-m4`, with no high-cardinality dimensions."
