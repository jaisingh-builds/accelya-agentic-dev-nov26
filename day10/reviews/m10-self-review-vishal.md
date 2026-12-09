# Part B · Self-review against the production-readiness checklist (before the circle)

Reviewer: `vishal` (self)  ·  Reviewed: `vishal`  ·  Branch: `day10-vishal`  ·  Commit: `7804061` (+ Part B files)
Live estate: account `590183707269`, run `vishal-d10-001` re-run 16:08Z on 2026-12-09.
An earlier run in sandbox account `211125715943` (expired) is the evidence for the R-NOMODEL path.

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 2 | `day8/tests/run_tests.py`: decide 24/24, risk 23/23, decider 35/35 → READY TO DEPLOY. `day10/tests/run_tests.py`: determinism 3/3. Scope in walkthrough minute 0-1 and query 13's header: booking seeded, settlement projected |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | `replay.py --replay rp1`: 6/6 `refund.duplicate_skipped`, waits 90 s for Firehose, then fingerprints equal: idempotency `636b3312…`, tickets `8af15751…`, decisions/ `d9417abd…`. Verdict UNCHANGED. New dedup ids, so SQS dedup was not what saved it |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 1 | FIFO group = PNR: API integration `MessageGroupId=$input.path('$.pnr')`, dedup id = event_id (`day8/template.yaml:427`); `replay.py` does the same. R-STALE is only shown by tests (`day8/tests/test_handler.py:131`, `decide.py:39`), **not in my run**: no older event was sent for a decided ticket |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | `Decimal` in enrich → Parquet `decimal(12,2)` → `CAST(... AS DECIMAL(12,2))` in SQL. `12_over_refund`: 0 rows. `13_settlement`: approved_refund only when APPROVE; F6CCJF MANUAL_REVIEW 63,520.00 kept OPEN, not deducted |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | `11_reconcile` (FULL OUTER JOIN on event_id): 6/6 OK before replay (archived 1, decided 1) and after (archived 2, decided 1). `queues.sh`: FIFO, DLQ, m4 DLQ all 0 / 0 |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 2 | `insights.py trace 30 --run vishal-d10-001`: file.received / zone.written 16:08:53 (`-batch`), job.finished 16:09:19 (`-job`), EQG4Z3 inference.scored + refund.decided 16:10:03 (`-EQG4Z3`). Batch side is per file (explained in the trace note) |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | Timeouts → R-NOMODEL **shown** in the first run (GEL975, CVMQ9S: `inference.failed ReadTimeoutError` → MANUAL_REVIEW R-NOMODEL). DLQs 0 everywhere, so nothing to dispose. **Poison → DLQ not shown today** |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 1 | `day9-vishal` commit `d009145`: 4 alarms (inference-error-rate, container-task-failed, decider-errors, batch-failures), each with a runbook line and thresholds from facts (e.g. 5-8 s cold start vs 2 s timeout → 3 of 5 minutes > 50%). **But the m9 stack isn't deployed in this account**: `alarms.py` shows only m8's 3 (dlq-not-empty, oldest-message-age, queue-depth, all OK) |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 1 | Good: API → SQS role allows only `sqs:SendMessage` on the refund-events ARN (`day8/template.yaml:389`); logs carry ids and counts; decision records have no name or email; SNS carries a masked PNR. **Findings:** `day4/template.yaml:58` uses managed `AWSLambdaBasicExecutionRole` (Day 1 shows a scoped log policy works); `day8/template.yaml:188` puts ECR pull actions on `Resource: '*'`; only `GetAuthorizationToken` needs `*`, the other three can be scoped to the image repo. Replay runs as my own sandbox user |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 1 | Log retention is set in the m4/m5/m8 templates (`RetentionInDays`). **The Day 9 cost review isn't on my branch** (`day9/reviews/m9-cost-review` is still the template). Cleanup is due in Lab 5. The SageMaker endpoint is the cost to name |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 2 | F6CCJF MANUAL_REVIEW R-HIGHVALUE → SNS (masked PNR) → review inbox: `$INBOX` ApproximateNumberOfMessages = 1 (read it with `day8/scripts/inbox.py $INBOX` during the demo; it deletes on read). `15_open_reviews`: 1 row. Gap: nothing writes the person's decision back |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 1 | Prompts kept in `day1`–`day6/prompts/`. Rejected output: the first replay verdict, accepted only once every outcome was counted. **No Day 10 prompt and output log on the branch**: add the prompts used for capstone_flow / SQL / replay |

**Total:** `18 / 24`  ·  **Verdict:** ready after fixes

**The three most important fixes** (these go straight into my backlog):
1. **Show the failure paths live (rows 3, 7):** send an older cancellation for a decided ticket (expect REJECT R-STALE, ticket state unchanged), and one poison message to the queue (expect DLQ + alarm `dlq-not-empty`). Write down a disposition for it.
2. **Observability and cost in THIS account (rows 8, 10):** deploy the m9 stack so `alarms.py` shows the 4 runbook alarms next to m8's 3; push the Day 9 cost review with every WATCH line decided.
3. **Least privilege (row 9):** replace the managed policy in Day 4 with a scoped log policy; scope the three ECR pull actions in Day 8 to the serving image repository; give replay its own role instead of a person's credentials.

**What the two runs taught (worth one sentence in the walkthrough):** the SAME six tickets were decided differently in
the two accounts. GEL975 and CVMQ9S were MANUAL_REVIEW R-NOMODEL in the first run (model timeouts at 2000 ms after
warm-up) and APPROVE R-SAVER in the second (all 5 scored, ~300 ms warm). The rules are deterministic; the OUTCOME also
depends on endpoint latency. That makes backlog item 3 (timeout from measured p99 latency, plus re-scoring R-NOMODEL) a
correctness item, not just a tuning item.

**One thing a peer may have done better than me:** (fill in after the circle)
