# M4 peer review - akhil reviews akhil

Use `docs/HITL_REVIEW_TEMPLATE.md` for the 5-dimension score. Paste the evidence below.
(Evidence captured live during the deploy session on account 730335594920; the sandbox token
has since rotated, so a re-run needs fresh credentials.)

## Evidence (paste the output, don't summarise it)

| Check | Command | Result |
|---|---|---|
| Tests | `python3 day4/tests/run_tests.py` | **23/23, structure OK** -> READY TO DEPLOY (`structure 13/13, unit 13/13, logging 6/6, functional 4/4`) |
| Logging contract (deployed) | `aws logs tail $LG --since 30m --format short \| python3 day2/scripts/check_logs.py -` | **CONFORMANT** (7 application lines checked, 0 violations) |
| correlation_id on every line | `aws logs tail $LG --since 30m --format short \| grep -c '"correlation_id"'` vs total | **12 of 12** (7x d4-001, 2x d4-002, 3x m4-e68d7380-319) |
| Retention | `aws logs describe-log-groups --log-group-name-prefix $LG --query 'logGroups[0].retentionInDays'` | **14 days** (was null/forever; changed via template edit + redeploy) |
| Manifest | `aws s3 cp s3://$B/manifests/.../ticket_issue_AI_2026-11-25.csv.manifest.json -` | **balanced: true** - rows_in 42 = validated 21 + flagged 1 + duplicates 1 + quarantined 19 (format 9, required 2, referential 5, business 3) |

Observed message sequences (deployed, all under one correlation id):
- `akhil-d4-001`: `file.received` -> 5x `zone.written` -> `file.processed` (cold_start true)
- `akhil-d4-002` (same bytes re-uploaded): `file.received` -> `file.already_processed` (cold_start false)
- `m4-e68d7380-319` (resend, no metadata): `metadata.missing` -> `file.received` -> `file.quarantined` (whole file -> quarantine/schema/)

## Read the code (one line each)

1. **Where does a transient S3 error end up vs a bad record?** Different paths, as designed:
   a transient `ClientError` (TRANSIENT_CODES or HTTP >= 500) raises `RecoverableError` in `service._reraise`,
   the handler logs `file.retry` and re-raises -> Lambda retries twice -> `ProcessorDLQ`. A bad record never
   raises at all: `classify()` routes it to `quarantine/<reason>/` with a `source_line`/`rule_id` sidecar.
2. **One log call, could it carry a payload?** `logger.info("file.processed", extra={"key": key, "record_count": n})` -
   `key` is the S3 object key (an identifier the contract allows), `record_count` is a count. Neither is a row
   or field value; `test_no_payload_value_is_logged` and the live `check_logs.py` run prove it.
3. **What makes a second run a no-op?** `service.py` `_read_manifest()` + the three-hash comparison:
   `existing["source_sha256"] == source_sha and existing["rules_sha256"] == ruleset.rules_sha256 and
   existing["ref_data_sha256"] == ruleset.ref_data_sha256` -> `status: already_processed`, zero put_object calls
   (verified live: `akhil-d4-002` produced only `file.received` + `file.already_processed`).
4. **One change before production:** wire a CloudWatch alarm on `ProcessorDLQ` depth > 0 (and on
   `file.quarantined`/`quarantine/schema` frequency) to an ops SNS topic. Today the DLQ exists but nobody is
   paged - a poison event could sit unprocessed until someone goes looking.

## 5-dimension score (docs/HITL_REVIEW_TEMPLATE.md)

| Dimension | 0-3 | Notes |
|---|---|---|
| Correctness | 3 | 23/23 incl. 42/42 routing parity with Day 3 and byte-identical zones; manifest balances by construction |
| Security | 3 | Least-privilege role (read raw/manifests, write zones only), SSE, public access blocked, no payloads or exceptions in logs |
| Observability | 3 | Contract-conformant deployed logs (CONFORMANT), correlation_id on 12/12 lines incl. minted ids, classified error types, deliberate 14-day retention |
| Scalability | 2 | Idempotent (hash-checked manifest), warm-container-safe (`clear_state=True`), rules cached per container; no load test at 10x and single-Python-process throughput unproven |
| Cost | 2 | Serverless pay-per-use, 1 of 10 Lambdas, no idle resources; no quantified cost on the artefact itself |
| **Total** | **13/15** | PASS threshold: >=12 and every dim >=2 |

## Verdict

**PASS** - ready for review by a second human.
Single most important fix: add a DLQ-depth alarm to SNS ops-alerts (currently failures land in
`accelya-m4-akhil-processor-dlq` silently - the observability loop isn't closed).
