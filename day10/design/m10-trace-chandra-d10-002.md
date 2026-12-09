# Day 10 · Redeployment and evidence rerun

Participant: Chandra · Run: `chandra-d10-002` · Date: 2026-12-09 UTC

**Result: deployments, local tests, live integration, all five SQL queries and live replay PASSED.** This is a fresh deployment in the replacement sandbox, identified in private session metadata by account suffix 9352. Previous run `chandra-d10-001` and its proof were preserved; this note does not combine the two accounts' evidence.

Booking remains SEEDED and settlement PROJECTED. No external payment, manual-review approval, cleanup, commit or push was performed. This happy-path evidence is not production sign-off.

## Evidence files and submission

- Dated command transcripts: `day10/runs/chandra-d10-002-evidence/`.
- Each stage has a `.log` containing its command, UTC start/end, output and exit code, plus a `.result.json` status record.
- `session.json` pins the profile/region and hashes the account identity. The capture utility refuses subsequent stages if the configured account changes.
- Original local run manifest: `day10/runs/chandra-d10-002.json`.
- Full live replay proof: `day10/runs/chandra-d10-002-replay-4fb941e8.json`.
- Portable submission bundle: `day10/design/m10-evidence-chandra-d10-002.zip` contains the sanitized transcripts/status records, replay proof and this note.

The runs directory is git-ignored. Attach the ZIP when sending evidence, or explicitly include the ZIP in a later approved submission. Merely pushing the source branch would not include the loose logs.

Account numbers and recognized credential fields are redacted from captured output. Credential-configuration commands and shell history were not captured. These are operator/test transcripts, including requested Athena financial reports; they are distinct from the application's identifier-only logging contract. No passenger names/emails or raw cancellation bodies were added to the transcripts.

## Log index

Paths below are within `day10/runs/chandra-d10-002-evidence/`.

| Log | Evidence | Result |
|---|---|---|
| 00-preflight-retry.log | UTC time, valid six-ticket dry plan, initial account estate inventory | PASS |
| 01-deploy-m5.log | SAM managed-bucket bootstrap and m5 stack creation | PASS |
| 02-deploy-m4.log | Processor build and m4 stack creation | PASS |
| 03-deploy-m8.log | Decider build, initial deployment, model artifact publication and endpoint deployment | PASS |
| 04-build-image.log | CodeBuild result, ECR digest and validated fixture upload | PASS |
| 05-deploy-m10.log | Analytics stack creation | PASS |
| 06-local-tests.log | Capture redaction tests, capstone suite, existing Day 8 suites and determinism | PASS |
| 07-stack-status-retry.log | All four course stacks ready; SAM managed bucket stack ready | PASS |
| 08-capstone-flow.log | Six-row batch upload, accepted manifest, successful task, warmup and six HTTP-accepted cancellations | PASS |
| 09-traces-and-operations.log | Full run and one-PNR CloudWatch traces; alarms and queues | PASS |
| 10-powertools-messaging-model.log | Deployed layer/version, InService endpoint, FIFO/redrive configuration, SNS subscription and masked review notification | PASS |
| 11-athena-all-queries.log | Five SQL files, full results, scanned bytes and QueryExecutionIds | PASS |
| 12-live-replay.log | Six replay sends and UNCHANGED verdict | PASS |
| 13-logging-contract.log | Initial processor/task/decider logging checks | PASS |
| 14-post-replay.log | Reconciliation again, six observed replay outcomes, final logging/alarms/queue checks | PASS |

Two failed operator setup attempts are deliberately retained, not hidden: `00-preflight.log` used Windows' WSL launcher instead of Git Bash and therefore could not load the Windows virtual environment; `07-stack-status.log` had a shell-quoting error in a diagnostic query. Absolute Git Bash selection and the corrected query resolved them in the corresponding retry logs. Neither was an application or AWS deployment failure. All 15 required successful stages above have exit code 0.

## Deployment and test results

- m4, m5 and m10: CREATE_COMPLETE; m8: UPDATE_COMPLETE.
- m5 initialized SAM's shared artifact bucket before the remaining deployments, avoiding the earlier parallel-bootstrap race.
- ECR image: `accelya-m5-chandra-enrich:v1`, CodeBuild SUCCEEDED; digest `sha256:9607da55bc997156147b609e435d62b8cbbc6cddbce85292b440e9453c5d9c2a`.
- Decider: Active, CODE_VERSION `4a58ca6`, timeout 30 seconds, deployed Powertools Python V3 layer revision 44. New local capstone/evidence scripts remain uncommitted; the deployed revision is not a commit of those scripts.
- Model endpoint: `accelya-m8-chandra-refund-risk`, InService.
- FIFO visibility timeout: 180 seconds; redrive maxReceiveCount: 5; source/dead-letter queue relationship recorded.
- SNS review subscription targets the SQS review inbox. The masked R-HIGHVALUE notification was observed with visibility timeout 0, not deleted. Review inbox visible count was 1, in flight 0 at the check.
- Local verification: capture-redaction tests 5/5; capstone tests 20/20; decide 24/24; risk 23/23; decider 35/35; fresh-state determinism 3/3.

## Live trace and identities

The full trace returned 52 rows. Six cancellations were decided; five eligible refunds were scored successfully. The high-value ticket was held by rules before model scoring.

For PNR **RW2DUG**, ticket **098-7700000186**, event **evt-b1fd051636375253433d102f**, the correlation is `chandra-d10-002-RW2DUG`. Batch logs at 17:36:49 UTC record file.received, zone.written and file.processed under `chandra-d10-002-batch`. The PNR-specific model and decision messages are at 17:38:12 UTC. The batch boundary is file/job-level; use source_key/source_line and the local run manifest to link the ticket, not a fabricated per-ticket batch log.

ECS task: `948a2c57301b4551b859adab61f32c26`; the flow checked STOPPED and enrich exit code 0 before posting cancellations. Each cancellation was HTTP 200 between 17:38:10 and 17:38:15 UTC; the subsequent logs/SQL, not HTTP alone, establish the decisions.

| Event ID | PNR | Ticket |
|---|---|---|
| evt-176f54bf6674d1e33e338106 | 4QQMH7 | 098-7700000130 |
| evt-4968429511c37acc835027dc | ZX3RX5 | 098-7700000191 |
| evt-54403aa58dd897a737af67a3 | 5AZGME | 098-7700000193 |
| evt-b1fd051636375253433d102f | RW2DUG | 098-7700000186 |
| evt-be1a279e264854eb13c20879 | 29GCSP | 098-7700000132 |
| evt-f78e501a4907a780a0b331c2 | K9WFTD | 098-7700000032 |

## Athena results

| Query | Result | QueryExecutionId |
|---|---|---|
| 11 reconciliation, before replay | Exact six expected IDs, all OK; one archived delivery/publication/decision ID per event | d5f256ec-3598-412a-a02e-71e8268a7fe6 |
| 12 over-refund | Zero findings | 856d845d-a7a9-4837-97b9-62e001c3a213 |
| 13 projected settlement | Six tickets; no missing/duplicate curated rows; five PROJECTED, one OPEN_REVIEW | 88ce2c1b-2672-4085-bc21-b148bd52fe4e |
| 14 totals | INR gross 104924.48, approved refunds 11328.93, projected net 93595.55; awaiting review 1, unresolved tickets 0 | b9158f3e-5eef-4a54-a352-47c651324978 |
| 15 open reviews | ZX3RX5, ticket 098-7700000191, R-HIGHVALUE | de0f0918-4e89-4fe6-ba22-b82fa523bc7c |
| 11 reconciliation, after replay | Same six expected IDs, all OK; two archive receipts, one publication/decision ID each | 34c6e991-65d6-444c-9855-466a944132e9 |

RW2DUG's INR fare/refund/projected net: **2710.50 / 2032.88 / 677.62**. The high-value review is still open, not approved or paid. An unresolved-ticket count of zero means matching succeeded, not that the human review is complete.

## Live replay proof

Prefix: `chandra-d10-002-replay-4fb941e8`. Sent at 17:42:47–49 UTC; UNCHANGED verdict at 17:46:05 UTC. Original bodies and PNR groups were preserved; deduplication IDs were new. Every one of the six exact event IDs was observed as refund.duplicate_skipped.

| Durable state | Before count | After count | Identical SHA-256 before/after |
|---|---|---|---|
| Idempotency table | 6 | 6 | 9e9f731ac51fbe6696d213d1b81c627bb75d01476efdb19d81c10c8b5ac2caa1 |
| Ticket table | 6 | 6 | d1e858a8ef6a186cb159d71f245808830f115d9ac64db26906bac262b98a6ee1 |
| Decision records | 6 | 6 | 1c0e5afa780c85fd6af28d1fb705f006a57bfe208c7b57483b58fbc0d4d25b49 |

Replay used 180-second before/after settling windows. The archive intentionally grew and is excluded from unchanged-state claims. Live replay idempotency and local fresh-state determinism are separate claims. Existing downstream deduplication requirements and retention limits still apply.

## Final operational state and limitations

- Logging contract v1.3: processor 3 application lines, enrich task 32, decider including replay 29, all CONFORMANT: **64 unique sampled application lines**. The initial 17 decider lines were checked again within the final 29; they are not counted twice.
- Three deployed m8 alarms OK, none in ALARM. Day 10 does not deploy the m9 dashboard/extra alarms.
- Source queue, events DLQ and processor DLQ: visible 0, in flight 0.
- No new poison-event/model-timeout drill, complete IAM/cost review, human sign-off or business-review resolution is claimed.
- Previous evidence and presentation files still describe run 001 where labelled; this note and the new ZIP are the authoritative evidence for run 002.
- No stacks, queues, inbox notifications or existing evidence were deleted. No cleanup, commit or push was performed. The estate remains deployed pending explicit cleanup approval.
