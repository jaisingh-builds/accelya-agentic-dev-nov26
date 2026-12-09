# Part B · Peer review against the production-readiness checklist

Reviewer: `shoaib`  ·  Reviewed: `shoaib`  ·  Their branch: `day10-shoaib`  ·  Commit: `6988844`

**Format note:** no peer was available, so this is an expert-style review of my own capstone. It is scored as
an AWS reviewer would score it: against the live estate (`accelya-m4/m5/m8/m10-shoaib`, us-east-1) and the branch,
evidence only. Checks were run on 2026-12-10 for this review, not copied from the walkthrough.

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 2 | `day8/tests/run_tests.py`: decide 24/24, risk 23/23, decider 35/35 -> READY TO DEPLOY. `day10/tests/run_tests.py`: 3/3 DETERMINISTIC. Expected 6/6 = actual 6/6 (`runs/shoaib-d10-001.json`). Seeded and projected are stated in `capstone/README.md` and in the walkthrough. Note: `day4/tests` gives 22/23 on Windows only: `test_zones_are_byte_identical_to_day3` builds the expected S3 key with `\` separators. A test-portability defect, not a processor defect |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | `runs/shoaib-d10-001-rp1.replay.json`: 6 sent, 6/6 `refund.duplicate_skipped`. Fingerprints before = after (idem `296ce65e37be0835`, tickets `7e4cfc0c89ce4647`, decisions `8ab98d9e3461cdf7`), judged after all outcomes plus the Firehose buffer. New `MessageDeduplicationId` per replay (`replay.py` send()). Reconcile after the replay: deliveries 2, decisions 1 |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 2 | API mapping `MessageGroupId=$.pnr` (`day8/template.yaml` RequestTemplates); replay uses `MessageGroupId = pnr`. R-STALE uses `advance=False` (ConditionCheck, no update) in `store.py` commit; the golden "late older" case passes the determinism test. Gap: the replay sorts by arrival, not `(pnr, cancellation_timestamp, event_id)` as REFERENCE_ARCHITECTURE hop 10 requires. Harmless here (one event per PNR) |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | Event `fare_amount` is a string by schema (floats rejected: golden "schema invalid"); `decide.py` `_money` uses Decimal ROUND_HALF_UP; Parquet `decimal(12,2)`; SQL `CAST(refund_amount AS DECIMAL(12,2))`. `12_over_refund.sql` 0 rows. `13/14` deduct only `decision = 'APPROVE'` (SAVER 3458.00 -> refund 2593.50 = 75 %, exact) |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | `11_reconcile.sql`: 6 rows, 6 OK, matched by event_id (FULL OUTER JOIN archive x decisions), Firehose duplicates removed by `DISTINCT`. `queues.sh`: main, DLQ and processor DLQ all 0. **Defect found and fixed after this review:** `12/13/14` scoped curated rows by `source_key LIKE '%{run}%'`, so a run id that is a prefix of another matched its files: run id `shoaib-d10-00` matched this run's 6 rows. Now `LIKE '%\_{run}.csv' ESCAPE '\'`: the same wrong id matches 0 rows, and this run's results are unchanged (12: 0 rows; 13: 6 rows; 14: net 86483.50). **Still open:** all queries hard-code a 7/14-day window, so a run older than that silently returns empty |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 2 | `insights.py trace 90 --run shoaib-d10-001`: m4 `file.received` 17:57:15 -> m5 `job.finished` 17:57:43 -> m8 `inference.scored` + `refund.decided` 17:58:38 for KRC9ZG (`shoaib-d10-001-KRC9ZG`). The thin spot (batch hops file-level, not PNR) is named in the trace note with a proposed fix |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | Covered offline: decider 35/35 includes the dead-lettering trail and the R-NOMODEL deadline path; `capstone_flow.py` warms the endpoint and counts `event.dead_lettering` as a terminal outcome; DLQ counts are 0 (nothing to dispose of). **Not shown live in the capstone:** no poison event or model timeout was injected in `shoaib-d10-001`, and there is no capstone story with an expected R-NOMODEL or DLQ outcome |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 1 | `alarms.py`: 3 alarms, 0 in ALARM, each with a runbook line (DLQ not empty -> H4; oldest message > 300 s; depth > 50 x 3 min). These are the Day 8 template's alarms, not ones I sized. My 4 Day 9 alarms (`ff67a3d`, `day9/template.yaml`: inference error rate 0.5, container task failed, decider errors > 0, batch failures > 0) are not deployed today, and the branch has no written rationale for their thresholds |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 1 | PII: `check_logs.py` on 28 live decider lines -> CONFORMANT, 0 lines with passenger, email or amount fields; the capstone sends no `passenger_name`/`contact_email`; the inbox shows a masked PNR (`KT****`). **But** `iam_review.py`: 5 findings. `RefundDeciderRole` uses `AWSLambdaSQSQueueExecutionRole` + `AWSLambdaBasicExecutionRole` (`Resource "*"` for sqs:Receive/DeleteMessage and logs), where a policy scoped to the one queue and log group works; m4 `ProcessorRole` and m5 `ExecutionRole` use managed policies too. And the refund events FIFO has **no queue resource policy**: any principal in the account with `sqs:SendMessage` can inject events that skip API validation (the replay did, as the sandbox user) |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 1 | `cost_check.py`: **2 WATCH lines undecided.** `/aws/sagemaker/Endpoints/accelya-m8-shoaib-refund-risk` retention NEVER EXPIRES, and bucket `accelya-m4-shoaib-*` has NO lifecycle rules. Other log groups are 7-14 days; the m8 bucket has 5 lifecycle rules; ECR has a lifecycle; the Athena cut-off is 100 MB. No `m9-cost-review.md` on `day9-shoaib`. Cleanup is not run yet (deliberately: the estate stays up for review) |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 2 | `inbox.py $INBOX`: `decision=MANUAL_REVIEW refund_rule_id=R-HIGHVALUE event_id=shoaib-d10-001-KT9YF9 pnr=KT****` (1 message). SNS filter `decision: [MANUAL_REVIEW]` (`day8/template.yaml`). `15_open_reviews.sql` lists it (77329.50 INR held); `13/14` hold it out of the net. Gap: there is no reviewer-outcome record, so a review can never close |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 1 | Rejected output named, with the reason (BUSINESS fare band 15k-35k: no matching bookings; `capstone_flow.py` STORIES) and the least-trusted output (the outcome wait, which failed live on the `$LG` path and was fixed in `96b28c9`). **But** the prompts and the assistant's outputs for Day 10 are not kept in the repo; only the resulting code is |

**Total:** `19 / 24`  ·  **Verdict:** ready after fixes

The money path is production-grade: idempotent, deterministic and Decimal, with reconciliation by ID and a
replay proven against live state. The deductions are all around it: who can reach the queue, the IAM scope,
failure paths not exercised end to end, and cost/observability decisions not written down.

**The three most important fixes** (these go straight into their backlog):
1. **Close the side door to the money path.** Add a queue resource policy on `refund-events.fifo` that denies
   `sqs:SendMessage` to everyone except the API integration role and a dedicated replay task role. Replace the
   managed policies on `RefundDeciderRole` (and the m4/m5 roles) with policies scoped to the one queue ARN and
   log-group ARN. Today the strongest control in the design (schema validation at the API) can be skipped by any
   principal with SQS access in the account.
2. **Make the reconciliation queries run-exact and window-safe.** Match curated files on the exact name suffix
   (`source_key LIKE '%\_{run}.csv' ESCAPE '\'`), not a substring (**done**: run id `shoaib-d10-00` matched 6 rows
   before, 0 after). Still to do: derive the `ingest_dt`/`settlement_date` bounds from the run date instead of
   `current_date - 7/14 days`, e.g. a `{date}` parameter in `athena10.py`. Otherwise reconciling an older run
   returns empty results that look healthy.
3. **Prove the failure paths in the capstone itself.** Add a poison story (event that passes the API but fails
   in the decider, e.g. a ticket missing from the booking ref -> BookingNotFound -> 5 retries -> DLQ) and a model
   timeout story (expected R-NOMODEL). Then show `event.dead_lettering`, the DLQ count and its disposition, so
   checklist row 7 is evidenced live rather than by unit tests.

**One thing they did better than you:** the expected outcome of every story is computed by the decider's own
`decide()` and the model-card formula, so "6/6 as expected" is a real test rather than a hand-written list.
And the replay refuses to take its "before" fingerprint until every decision is emitted and in `decisions/`, so
a Firehose delay can't fake a CHANGED (or UNCHANGED) verdict.
