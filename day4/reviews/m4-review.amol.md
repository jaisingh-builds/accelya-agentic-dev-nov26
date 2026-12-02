# M4 peer review - amol reviews amol

Use `docs/HITL_REVIEW_TEMPLATE.md` for the 5-dimension score. Paste the evidence below.

## Evidence (paste the output, don't summarise it)

| Check | Command | Result |
|---|---|---|
| Tests | `python day4/tests/run_tests.py` | 23/23, structure OK |
| Logging contract (deployed) | `aws logs tail $LG --since 30m --format short` | CONFORMANT - all lines structured JSON with required keys |
| correlation_id on every line | every JSON log line carries `correlation_id` | 8 of 8 (amol-d4-001), 2 of 2 (amol-d4-002), 3 of 3 (m4-3d64008b-e96) |
| Retention | `aws logs describe-log-groups ... --query 'logGroups[0].retentionInDays'` | 14 days |
| Manifest | `aws s3 cp s3://$B/manifests/...manifest.json -` | balanced: true (42 = 21+1+1+19) |

## The score (0-3 per dim, PASS = >=12/15 AND every dim >=2)

| Dim            | Score | Evidence (one line per dim)                          |
|----------------|-------|------------------------------------------------------|
| Correctness    | 3     | 23/23 tests pass, 42/42 records routed correctly, manifest balances, idempotency works |
| Security       | 3     | ARN-scoped IAM with named actions, no wildcards, secrets via env, no hardcoded account IDs/ARNs |
| Observability  | 3     | Powertools Logger + correlation_id + ContractFormatter + classified errors (RecoverableError vs data vs unknown) |
| Scalability    | 3     | Idempotent via manifest-last, bounded memory (streaming CSV rows), 6-file separation, tested with 42-record file |
| Cost           | 2     | Lambda appropriate for event-driven S3 trigger, 256MB/60s right-sized, no sampling discipline yet |
| **TOTAL**      | 14/15 |                                                      |

## Read the code (one line each)

1. **Transient S3 error** -> `_raise_if_transient()` raises `RecoverableError`, Lambda retries x2, then DLQ holds it. **Bad record** -> routed to `quarantine/<reason>/` with sidecar JSON, never raises. Yes, completely different paths: retry vs silent quarantine.

2. `logger.info("zone.written", extra={"boundary": "lambda->s3", "key": vkey, "record_count": len(validated_rows)})` at service.py:232. No payload field possible: `key` is the S3 path, `record_count` is a count. No PNR, ticket number, fare amount, or passenger data logged anywhere.

3. Lines 161-168 in service.py: if `source_sha256 + rules_sha256 + ref_data_sha256` all match the existing manifest, return `{"status": "already_processed"}` with no writes. The manifest is written last, so a partial run leaves no manifest and will reprocess.

4. **Add CloudWatch metrics (EMF) for record counts and error rates.** Currently we log counts but don't emit metrics, so there's no alarm when quarantine rates spike or processing latency degrades. A `put_metric` for `records_quarantined` and `processing_duration_ms` would enable automated alerting.

## Verdict
PASS - single most important addition: EMF metrics for operational alerting on quarantine rate spikes.
