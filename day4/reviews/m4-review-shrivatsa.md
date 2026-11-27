# M4 peer review - shrivatsa reviews shrivatsa (SELF-REVIEW)

Drafted with an AI assistant from live evidence on 2026-11-27. This is a self-review of work the same
person and assistant built, so it is biased toward the author's blind spots. A neighbour should still
review the branch independently. Scoring uses `docs/HITL_REVIEW_TEMPLATE.md`.

Artefacts: `day4/src/processor/service.py`, `handler.py`, `log.py`, `day4/template.yaml`
Deployed stack: `accelya-m4-shrivatsa` (us-east-1, standard sandbox). Commits on `day4-shrivatsa`:
`486c454` rules, `b1338c6` service, `d9133d8` handler, `5969000` retention 14.

## Evidence (output pasted from the commands, trimmed)

| Check | Command | Result |
|---|---|---|
| Tests | `python3 day4/tests/run_tests.py` | **23/23**, structure OK (13/13), "READY TO DEPLOY" |
| Logging contract (deployed, **application lines only**) | `aws logs tail $LG --since 3h --format short \| grep '{"ts"' \| python3 day2/scripts/check_logs.py -` | CONFORMANT, 24 application lines |
| Logging contract (deployed, **before the failure test**, up to 06:59Z) | same, filtered by time | CONFORMANT, 12 application lines |
| Logging contract (deployed, **whole log group**, template command, `--since 3h`) | `aws logs tail $LG --since 3h --format short \| python3 day2/scripts/check_logs.py -` | **48 non-conformant lines**. All are the Lambda runtime's free-text Python traceback lines from the deliberate AccessDenied test (3 attempts x 16 lines). `not one JSON object per record (free text?)` |
| correlation_id on every line | `grep -c '"correlation_id"'` vs total | 24 of 24 application JSON lines (96 lines in the group including platform and traceback lines) |
| Retention | `aws logs describe-log-groups ... retentionInDays` | **14 days** (was none / never expire) |
| Manifest | `aws s3 cp s3://$B/manifests/.../ticket_issue_AI_2026-11-25.csv.manifest.json -` | **balanced: true**, 42 in = 21 validated + 1 flagged + 1 duplicate + 19 quarantined (format 9, required 2, referential 5, business 3) |

Also verified in the cloud: same file re-uploaded (`d4-002`) wrote nothing (`file.already_processed`); bad-header file with
no metadata went whole to `quarantine/schema` with a minted id and a `metadata.missing` WARNING; an event the
role could not read (`AccessDenied`) was logged as `file.failed`, retried at about +1 min and +2 min with the same
request id, then landed in the DLQ (1 message). Not tested in the cloud: a transient error (`SlowDown`/5xx).

## Read the code (one line each)

1. **Transient vs bad record.** A transient S3 error is caught in `_get`/`_put` (`service.py:72-92`), turned into
   `RecoverableError` (`:81`, `:91`), logged `file.retry` by the handler and re-raised, so Lambda retries twice, then
   the DLQ holds it. A bad record never raises: `validator.classify` routes it, `process_object` writes it to
   `quarantine/<reason>/` with a sidecar and counts it in the manifest. Yes, different paths. Other ClientErrors
   (AccessDenied) re-raise unchanged and take the retry-then-DLQ path too, logged `file.failed`.
2. **Payload in a log call?** None found. The closest is `key` (`service.py:263`, `handler.py:62`): it is the uploader's
   file name (e.g. `raw/ticket_issue_AI_2026-11-25.csv`), not a record field. Other values are bucket, counts,
   `error_type` and `error_code`. A file name with characters outside the contract's `key` pattern would be
   flagged by the checker, not hidden. `test_no_payload_value_is_logged` passes against the real 42-row file.
3. **What makes a second run a no-op.** `service.py:177` reads the stored manifest; `:183-186` compares
   `source_sha256`, `rules_sha256` and `ref_data_sha256`, and on a match returns `already_processed` before any put.
   The manifest is written last, so a crash leaves no manifest and the retry runs cleanly.
4. **One change before production.** Reprocessing after a rules change overwrites outputs but never deletes the old
   ones, so a record that moved from validated to quarantined exists in both zones (no test covers it). See the fix below.

## Score (0-3 per dimension; PASS = >= 12/15 AND every dimension >= 2)

| Dim | Score | Evidence |
|---|---|---|
| Correctness | 2 | Spec met and edge cases tested (23/23, 42/42 routed, zone files byte-identical to Day 3, schema/unreadable/filename/empty). Capped at 2 by stale outputs on reprocessing, an untested blank-line difference from Day 3's writer, and `NoSuchBucket` (404) being logged as `file.missing`/`NoSuchKey`. |
| Security | 2 | IAM is ARN-scoped with named verbs and a `ListBucket` prefix condition, no wildcards, config via env. Not 3: PII is not tagged, and the raw `AccessDenied` text (account id, role ARN) is written to the runtime log and the DLQ message when a failure is re-raised. Not checked: bucket encryption and public-access settings. |
| Observability | 2 | Powertools Logger, correlation_id on 24/24 application lines, errors classified with `error_type`/`error_code`. No EMF metrics. **Contract caveat:** application lines are CONFORMANT, but the whole-group template command shows 48 violations from runtime traceback lines after a forced failure. A strict reading of "non-conformant scores at most 1" would make this 1; scored 2 because the violating lines are platform output, not our log calls. **Reviewer to decide.** |
| Scalability | 2 | Idempotent and fine for the real workload: the lab file is 2.9 KB, ran in about 95 MB, and Day 5 adds a container job for large files. The whole file is held in memory (several copies), but nothing documents or enforces a maximum input size, so memory is only bounded by assumption. Scored 2 on the condition that a max size is written down and enforced (see fix 2). Not tested at 10x. (First draft scored 1; revised after review discussion: the gap is a missing limit, not a design flaw.) |
| Cost | 2 | Event-driven Lambda and S3 suit small batch files; retention set to 14 days. No cost-per-record measure. Memory 256 MB with about 95 MB used. Cold starts billed about double on the first run. |
| **TOTAL** | **10/15** | |

**Logging contract (mandatory):** application lines CONFORMANT (24/24); whole log group 48 violations (runtime tracebacks only).

## Verdict
**REVISE** (10/15). Every dimension is now >= 2, but the total is below the 12/15 bar.

Single most important fix: **make reprocessing remove or overwrite stale outputs.** After a rules change the same
record can sit in `validated/` and in `quarantine/` at once, which silently gives downstream consumers wrong data.

## If REVISE: what to change

1. **Correctness** - on reprocess, delete the previous run's zone files for that source (or write to a run-scoped
   prefix and flip the manifest last). Add a unit test: validate, change rules so the record is quarantined, assert
   it is gone from `validated/`.
2. **Scalability** - document the maximum expected input size (for example "files up to N MB") and enforce it:
   check `ContentLength` before reading and quarantine oversized files so they fail cleanly instead of running
   out of memory. Streaming is not required for this workload.
3. **Observability** - add EMF counts (validated, quarantined, duplicates) and decide how to treat runtime traceback
   lines (log group data protection, or narrower reader access).
4. **Security** - tag or document the PII fields; confirm bucket encryption and block-public-access in the template.

**Next iteration prompt addition:** "On reprocessing a file, outputs from the earlier run for the same source must not
remain; add the test that proves it. Reject files above a documented maximum size before reading them."
