# Labs 0–3 · One ticket, issue to projected settlement

Participant: `akhil` · Run: `akhil-d10-002` · Date: 2026-12-09 (UTC)
PNR traced: `5W77ZV` · Ticket: `098-7700000005` · Code deployed: `5e76ebe`

Scope: booking is seeded from shared reference data, not a booking event. Settlement is projected,
not a payment or remittance match. Part B / Defend It is reserved for the learner. No cleanup was run.

## 0. Setup and provenance

- Branch created from `origin/main` at `5e76ebe`; reviewed deployment copies are not staged.
- Supplied estate script returned `ESTATE READY`: m4 CREATE_COMPLETE, m5 CREATE_COMPLETE, m8 UPDATE_COMPLETE.
- `accelya-m10-akhil` CREATE_COMPLETE: three Glue tables and Athena workgroup `accelya-m10-akhil`.
- Endpoint `accelya-m8-akhil-refund-risk`, version `refund-risk-v1`; real scoring confirmed below, no fallback substituted.
- `python day8/tests/run_tests.py`: decide 24/24, risk 23/23, decider 35/35.
- `python day10/tests/run_tests.py`: determinism 3/3, DETERMINISTIC.
- `python day10/capstone/test_capstone.py`: 4/4 helper tests (pagination, completion deadline, archived redelivery, conflicting archived bodies).
- First deployment encountered SAM's parallel artifact-bucket creation race and Windows' denied python3 alias.
  Retried after the bucket completed, using an exported shell function `python3() { python "$@"; }`.
- Trial `akhil-d10-001` validated six high-value tickets. The runner was stopped before cancellation submission:
  this selection would not exercise model-scored approvals. Its batch/task artifacts remain; no data was deleted.
  The final run deliberately selects one high-value ticket and five lower fares, with distinct PNRs and unique event IDs.

### Integration boundary answers (before implementation)

All integration calls use the existing sandbox profile, scoped to the estate names resolved by env.sh;
no roles or permissions were added. Existing service roles handle downstream processing.

| Hop | Push/pull; sync/async and deadline | Payload | Principal / required actions on estate resources | Failure path | Correlation |
|---|---|---|---|---|---|
| CLI -> S3 raw | push, synchronous upload; then poll manifest up to 600 s | Module 4 CSV, locally classified first | sandbox caller: s3:PutObject on B4/raw, s3:GetObject on B4/manifests | stop on upload failure, timeout, unbalanced or non-six manifest; processor retains existing retries/DLQ | metadata correlation-id=`<run>-batch` |
| CLI -> S3 validated copy | pull source/push destination, synchronous | exactly this file's validated CSV | caller: s3:GetObject B4/validated, s3:PutObject B5/validated | stop on failure; no unrelated validated files copied | source metadata retained |
| CLI -> ECS -> curated S3 | push asynchronous task, poll STOPPED (10 s x 90) | existing enrich task definition; CORRELATION_ID override | caller: ecs:RunTask, ecs:DescribeTasks, iam:PassRole existing task roles; task role owns curated writes | reject task failures or any nonzero/missing exit code | `<run>-job` env |
| CLI -> API -> SQS | push synchronous POST, 30 s timeout; API acceptance is not a decision | Day 6 cancellation schema 1.0, synthetic contact fields; unique run+ticket event_id | API key for existing API integration; existing API role sends to FIFO | HTTP/network failure stops; wait up to 600 s for all six committed/emitted records | X-Correlation-Id `<run>-<PNR>` |
| CLI -> model warm | synchronous supplied warm helper | existing synthetic feature contract | caller: sagemaker:InvokeEndpoint on learner endpoint | helper failure stops before POSTs | helper's existing contract; scored per-PNR lines establish business trace |
| CLI -> archive -> replay queue | pull S3 then push SQS; await six duplicate outcomes up to 600 s | original bodies; new dedup IDs; PNR group unchanged | caller: s3:ListBucket/GetObject archive, sqs:SendMessage Q, logs:FilterLogEvents LG | refuse missing/conflicting event sets; stop if fingerprint changes or outcomes incomplete | unique `<run>-replay-<suffix>-<PNR>` attribute |
| CLI -> Athena / CloudWatch | query/poll existing helpers | SQL over run-scoped IDs; metadata-only trace fields | caller: Athena workgroup queries, Glue metadata, S3 analytics reads/results; Logs Insights on m4/m5/m8 groups | reject query failures and missing/mismatched results; respect 100 MB workgroup cap | run predicate / query IDs |

## 1. Flow and CloudWatch trace

`python day10/capstone/capstone_flow.py --run akhil-d10-002`

- CSV `ticket_issue_AI_2026-12-09_akhil-d10-002.csv`: 6 rows, locally validated.
- Manifest: rows_in=6, validated=6, flagged=0, duplicates=0, quarantined={}, balanced=true.
- Manifest source SHA256 `63cae87e796f01ef306a83ff4f30c25507646e2ce71319466ea9242c696dcf72`.
- Fargate task `01c1bcfc7daf4fbd94267fdca6d4c98b`: STOPPED, exit 0.
- 6 API responses HTTP 200; 6 idempotency records stored with emitted=true.
- CloudWatch trace: 53 application rows; 6 refund.decided and 5 inference.scored.

Trace command: `python day9/scripts/insights.py trace 60 --run akhil-d10-002`
(The time window must include this run when demonstrating later.)

| Hop | Time UTC 2026-12-09 | Log group | message | correlation_id |
|---|---|---|---|---|
| S3 raw -> processor | 13:04:40 | /aws/lambda/accelya-m4-akhil-processor | file.received | akhil-d10-002-batch |
| processor -> validated S3 | 13:04:40 | /aws/lambda/accelya-m4-akhil-processor | zone.written; file.processed | akhil-d10-002-batch |
| enrich -> curated S3 | 13:05:09 | /ecs/accelya-m5-akhil-enrich | partition.written; job.finished | akhil-d10-002-job |
| SQS -> decider | 13:05:58 | /aws/lambda/accelya-m8-akhil-refund-decider | batch.archived | akhil-d10-002-5W77ZV |
| decider -> SageMaker | 13:05:58 | /aws/lambda/accelya-m8-akhil-refund-decider | inference.scored | akhil-d10-002-5W77ZV |
| decider outcome | 13:05:58 | /aws/lambda/accelya-m8-akhil-refund-decider | refund.decided | akhil-d10-002-5W77ZV |
| projected settlement | Lab 2 query below | Athena (not a CloudWatch hop) | fare 4499.00 - approved 3374.25 = net 1124.75 INR | source_key / ticket_number joins |

The trace is thinnest across the batch/job side: these are file-level and job-level lines, not proof of a per-PNR
log at each hop. Source CSV, manifest and curated source_key connect membership; SQL separately proves the ticket row.
Per-ticket boundary logs would improve direct tracing but increase volume and identifier exposure; emit only identifiers,
not money or contact fields, if that operational requirement is accepted.

## 2. Reconcile and project settlement

Run each SQL with `python day10/scripts/athena10.py day10/capstone/sql/<file>.sql --run akhil-d10-002`.
`verify.py --run akhil-d10-002` also asserts the expected six IDs against the local flow manifest; equal counts alone are insufficient.

| Query | Actual result before replay | Athena query ID |
|---|---|---|
| 11 reconcile | six IDs, all OK; receipts=1 and emissions=1 each; no MISSING/EXTRA/OVERLAP | bdf624a7-22fb-4ffb-a96e-cf9a6f71d11b |
| 12 over-refund / missing curated fare | 0 rows | 460d020a-f0c3-4c4c-b565-b396867d1f62 |
| 13 projected settlement | six ticket rows (below) | 53b10f46-a830-43cb-a4ca-6d7f6b3ba5de |
| 14 totals | INR gross 160265.97; approved refunds 103426.23; projected net 56839.74; awaiting_review=1; undecided=0 | c9ac9051-8b8e-423d-bac2-f3cd590a58fa |
| 15 open reviews | MSUAK4 / 098-7700000012, R-HIGHVALUE, proposed 55714.99 INR | ea924556-a748-4fa7-9dae-98f49901d6f3 |

| ticket_number | PNR | decision / rule | fare INR | approved refund INR | projected net INR |
|---|---|---|---|---|---|
| 098-7700000001 | WK3DEG | APPROVE / R-BUSINESS | 44070.00 | 44070.00 | 0.00 |
| 098-7700000003 | QCJU4K | APPROVE / R-FLEX | 6961.00 | 6961.00 | 0.00 |
| 098-7700000005 | 5W77ZV | APPROVE / R-SAVER | 4499.00 | 3374.25 | 1124.75 |
| 098-7700000008 | V6U2YB | APPROVE / R-FLEX | 5918.99 | 5918.99 | 0.00 |
| 098-7700000012 | MSUAK4 | MANUAL_REVIEW / R-HIGHVALUE | 55714.99 | 0.00 | 55714.99 |
| 098-7700000017 | YQXQNR | APPROVE / R-BUSINESS | 43101.99 | 43101.99 | 0.00 |

All arithmetic uses DECIMAL. Totals are grouped by currency, never mixed across currencies. An open review's proposed
amount is not subtracted as an approved refund. The projected net is provisional, not a matched remittance or money moved.

## 3. Replay

`python day10/capstone/replay.py --run akhil-d10-002`

Replay correlation prefix: `akhil-d10-002-replay-29d3a5f7`.
Read the six unique original event bodies from S3 archive (not from the producer fixture), preserve MessageGroupId=PNR,
and use a new random MessageDeduplicationId per send so FIFO's short deduplication window does not hide delivery.
Checked stable fingerprints over 65 s before replay. Waited for every duplicate outcome, then 90 s (longer than the
configured 60 s Firehose buffering interval) before the after fingerprint. Compared complete DynamoDB row content,
not just counts; the S3 fingerprint includes sorted decision object keys and each object's content SHA256.

| State | Before | After |
|---|---|---|
| Idempotency rows | 6 | 6 |
| Idempotency SHA256 | ab23ec9c0e390580d40bd083c875ea1021533895e2997f276f9d0662ce3f5181 | identical |
| Ticket rows | 6 | 6 |
| Ticket SHA256 | 1fb9b98977f870c2ed159c6d11f5ccf8960977745e26eb30636fc7d916107288 | identical |
| Decisions S3 objects | 1 (six decision records) | 1 |
| Decisions SHA256 | c3f079e1d392197fdc3a6861fa9eb4519e37f4f6d71539f5c568b1c63a47fe07 | identical |
| Verdict | baseline stable | **UNCHANGED** |

All six replay outcomes were `refund.duplicate_skipped` from the decider log group on 2026-12-09:

| event_id | UTC time | message_id |
|---|---|---|
| akhil-d10-002-0987700000001-01 | 13:09:34.366 | d4345a30-a6d2-4c03-b803-66d58796251e |
| akhil-d10-002-0987700000003-01 | 13:09:34.441 | 1c013661-6b01-4edb-ab45-56d6162fc0bd |
| akhil-d10-002-0987700000005-01 | 13:09:34.660 | 00fa4571-f2ed-47b6-92b5-a513f23aa067 |
| akhil-d10-002-0987700000008-01 | 13:09:34.870 | f2744638-e339-459e-adf2-cc6df3de424f |
| akhil-d10-002-0987700000012-01 | 13:09:35.099 | 202334b9-a425-46aa-83e2-663e662a10d0 |
| akhil-d10-002-0987700000017-01 | 13:09:35.285 | 98e5fc06-3be3-44a1-b99d-038a6f872543 |

`python day10/capstone/verify.py --run akhil-d10-002 --phase after` passed again:

- Reconciliation query `a75de011-d6b8-461e-b1a4-9ed8b1c412e8`: all six IDs OK, receipts=2, emissions=1 each.
- Over-refund query `f720ee3f-911b-426a-9c1b-51736ef1c1ff`: zero rows.
- Settlement query `1a2a855a-d906-4548-9efc-f451f83eebe9`: the same six ticket rows and amounts.
- Totals query `f3d60a91-5ad2-4685-b5d6-638a062a3f1f`: gross/refunds/net/reviews unchanged.
- Open reviews query `6c97c6bf-13dd-4528-ac9e-4063f2d2a9da`: same one high-value review.

The two claims are separate: **replay idempotency** is demonstrated by six delivered duplicate outcomes plus unchanged
live fingerprints; **fresh-state determinism** is demonstrated by the supplied 3/3 local tests using the reviewed code.
Neither establishes exactly-once delivery for every failure mode. An emit/mark crash can re-emit a stored decision;
downstream consumers must deduplicate by decision_id as the reference architecture specifies.

What changes during replay: raw archive receipts and operational logs grow, intentionally (archive-first). Those are
not downstream refund state. Notifications are not part of this fingerprint; no new decisions were emitted in this run.
Live evidence is time-bound by sandbox lifetime; query IDs, trace times, fingerprints and commands are preserved here.
The integration's local `day10/runs/` artifacts are git-ignored; no credentials or producer contact payloads are committed.

## Lab 5 · authorized cleanup

On 2026-12-09, after the participant explicitly approved estate/data deletion and verified evidence had been pushed
in `1aac8ca`, ran `bash day10/scripts/cleanup_day10.sh akhil` using profile `accelya`, region `us-east-1`, in the verified
original sandbox. The command completed with exit 0; its left-overs check printed no remaining resources.

Independent read-only inventory checks confirm absence of the owned m4/m5/m8/m9/m10 active stacks and checked resources:
course S3 buckets/data, Lambda functions/log groups, DynamoDB tables, SQS queues (including the synthetic poison/DLQ),
SNS topics, API, Firehose delivery streams, SageMaker endpoint/config/model, ECR repository, CodeBuild project, active
ECS task definitions/cluster, Glue databases, Athena workgroups, IAM roles/customer policies, alarms/dashboards/rules,
and stack-tagged VPC/security-group/network-interface resources. The model/config were tracked by CloudFormation IDs
as well as prefixes because their generated names did not start with the learner prefix. The m9 stack was absent before
cleanup, not newly deleted. Successful API inventories returned no errors; see exact capture timestamps in `after.json`.

Evidence: `day10/capstone/artifacts/cleanup-akhil/before.json`, `after.json`, the three sanitized cleanup logs and
`MANIFEST.json` with SHA256 checksums. `day10/capstone/verify_cleanup.py --phase after --archive` reproduces the check
while the sandbox credentials remain available (`EXPECTED_AWS_ACCOUNT` must be set to the verified sandbox account).

Live demonstration commands in this document are now historical: the estate no longer exists. Committed run evidence
and the take-home readiness assessment remain in GitHub. Shared SAM bootstrap infrastructure and unrelated learner
resources were not targeted. The lab's local `git checkout -- day4 day5 day8` was deliberately not run, preserving the
participant's working copies. Production roadmap gaps remain distinct from completion of the GitHub-assessed labs.
