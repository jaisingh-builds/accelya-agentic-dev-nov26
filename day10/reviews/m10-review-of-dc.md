# Part B · Peer review against the production-readiness checklist

Reviewer: `pravin1`  ·  Reviewed: `dc`  ·  Their branch: `feature/my-branch-deepak-day10` (+ `-day7`, `-day9` for rows 1, 7, 8)  ·  Commit: `c173079`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

Method: I read their branch at `c173079` and ran their tests myself in a detached worktree. I could not query their
live estate (it is in their sandbox account), so rows 2, 5 and 6 rest on the outputs and fingerprints they committed.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 2 | I re-ran them: `-day10@c173079` `day8/tests/run_tests.py` → decide 24/24, risk 23/23, decider 35/35, READY TO DEPLOY; `day10/tests/run_tests.py` → 3/3 DETERMINISTIC; `-day7@7397f74` `day7/tests/run_tests.py` → decide 24/24, decider 18/18. Scope said out loud: `m10-walkthrough-dc.md` 0-1 (booking SEEDED from `bookings.json`, settlement PROJECTED) and backlog #1, #2. Their numbers add up: 112979.50 − 30154.94 = 82824.56 |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | `m10-trace-dc.md` §3: 6 sent, 6/6 `refund.duplicate_skipped` (12 Insights lines = 6 `batch.archived` + 6 skips, no `refund.decided`); fingerprints identical (idempotency `be6be13c873ca04a`, tickets `92d9ad31fa5e6328`, decisions `8685b5fa54d2a3e6`); reconcile afterwards: 2 deliveries, still 1 decision each; re-checked after a 2nd replay (3 deliveries, 6 OK) |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 2 | `day10/capstone/replay.py:152` sends with `MessageGroupId` = the archived group, else the PNR; queue is `refund-events.fifo`. R-STALE is covered by the golden tests above (`day7/tests`, 24/24 + 18/18) and their query 15 orders "latest" by `(cancellation_timestamp, event_id)`, the R-STALE order. Not shown live: no stale event was sent in `dc-d10-001` |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | Query 12 → 0 rows, and it checks both one decision > fare AND the SUM of APPROVEs per ticket > fare, after `DISTINCT` per event (Firehose is at-least-once): `day10/capstone/sql/12_over_refund.sql`. `CAST(refund_amount AS DECIMAL(12,2))` throughout; query 13 deducts only APPROVE (BBCJCE: open 79923.25, approved 0.00, net 79923.25) |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | Query 11 → 6 rows, 6 OK, matched by `event_id` (archive body ⟗ decisions); `queues.sh` all 0/0 (commit `71e68c3`). Their OVERLAP is the better definition: `count(DISTINCT decision‖rule‖amount)`, because `decision_id = event_id` makes a row count blind (`11_reconcile.sql` header). Their own HITL note admits MISSING/EXTRA/OVERLAP were never exercised |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 2 | `m10-trace-dc.md` §1: BBCJCE, `dc-d10-001-*`: `file.received` 07:42:37, `zone.written` 07:42:38 (m4), `job.finished` 07:43:41 (m5), `refund.decided` MANUAL_REVIEW R-HIGHVALUE 07:44:31 (m8), all via `insights.py trace`. Hop 5 is honestly "not scored" for R-HIGHVALUE, with another PNR (GEKT3S) as the scored example |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | Trail query exists (`-day7`: `day7/queries/dead_letter_trail.query`); DLQ counts are all 0, so no disposition is needed; the capstone stops before the API if the model warm-up fails (`m10-boundaries-dc.md:58`). But on Day 10 no poison message or timeout was driven through: the "7 of 8 `inference.failed` → R-NOMODEL" in run `dc-d9-001` is stated in backlog #4 with no committed output, and there is no Day 9 Lab 3 incident note on `-day9` |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 2 | `-day9`: `day9/template.yaml:133-262`: 4 alarms, each with a "Runbook -" line in `AlarmDescription`; every threshold has its fact in `day9/design/m9-lab1-dc.md` (e.g. queue-depth 50 = 2 × BatchSize 5 × MaximumConcurrency 5; 5 × 180 s = 15 min to DLQ). Today: `alarms.py` → 3 alarms, 0 in ALARM (walkthrough 0-1). Open: "One alarm I would NOT page on at night" is still `<dc: your call>` |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 1 | Good: they found that `refund-events.fifo` has no queue policy (only the review and ops inboxes do: `day8/template.yaml:276, 308`), so anyone with an IAM grant can skip the API key and schema (backlog #3), and that every capstone hop runs as the learner's profile (backlog #10). No PII printed (HITL review §1). But Day 9 Lab 4 isn't on `-day9`: no `iam_review.py` output, and the processor role still carries `AWSLambdaBasicExecutionRole` (`day4/template.yaml:58-59`), which the lab replaces with a scoped log policy |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 0 | No `cost_check.py` output and no WATCH decisions on `-day9` (no Day 9 Lab 4 commit). Retention is set, but only by the given templates (`day8/template.yaml` `MessageRetentionPeriod`), not by their own decision. Cleanup (Lab 5) not yet run. Their HITL review does flag the cost of full-table scans in `replay.py` (R1/R2), which they then bounded (commit `28c6363`) |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 1 | Query 15 lists the open review (BBCJCE, R-HIGHVALUE, 79923.25 INR), with "open" = the ticket's LATEST decision is MANUAL_REVIEW, plus age_hours / over_sla against a 24 h SLA (`15_open_reviews.sql`): strong. "Reaches a person" is only described (SNS → `accelya-m8-dc-review-inbox`, walkthrough Q&A). No `inbox.py $INBOX` output for this run |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 2 | `day10/reviews/HITL_REVIEW-capstone.md`: per-artefact score tables, REVISE ×3, with real rejected output: C1, where re-running the flow with the same run id silently overwrote the run's `validated/` file and dropped its tickets from `curated_tickets`; R1/R2, where the replay scanned the whole archive and tables. Fixes are in commit `28c6363` (`capstone_flow.py:66-74` refuses a used run id; `replay.py:68,87` reads only `ingest_dt=<run date>` and the next day). Prompts are named per lab (`-day7` `m7-lab1-dc.md:3`). Caveat: the HITL file says "draft prepared with Claude Code: every score and finding to be confirmed by dc", and that confirmation isn't recorded |

**Total:** `19 / 24`  ·  **Verdict:** ready after fixes

The capstone itself (rows 1-6) is complete and well evidenced. The points are lost on Day 9's security and cost work,
which isn't on their branch, and on "a person actually receives it" claims that are described but not shown.

**The three most important fixes** (these go straight into their backlog):
1. **Least privilege, shown, not described (row 9):** run `iam_review.py` and commit its output; replace
   `AWSLambdaBasicExecutionRole` on the processor role (`day4/template.yaml:58-59`) with a log policy scoped to its own
   log group; and do backlog #3 now: a `QueuePolicy` on `refund-events.fifo` that allows `sqs:SendMessage` only from
   the API role and one replay role. That's an S-sized change closing a path that skips the API key and the schema.
2. **Cost decided, and nothing left running (row 10):** run `cost_check.py`, write a keep/change decision for every
   WATCH line (the SageMaker endpoint and Fargate are the obvious ones), and after Lab 5 commit the cleanup output
   with an empty left-overs check.
3. **Prove the human and failure paths (rows 7, 11):** send one poison event and one cold-model wave through the
   capstone and commit the outcome: the DLQ trail plus its disposition, the R-NOMODEL decisions, and `inbox.py $INBOX`
   showing the MANUAL_REVIEW (including BBCJCE) reaching the review inbox. That also exercises the MISSING / OVERLAP
   paths of query 11, which they note were never hit. While there, fill the open `<dc: your call>` placeholders
   (alarm not paged at night, AI output trusted least, best prompt) and record that they confirmed the AI-drafted
   HITL scores.

**One thing they did better than you:**
They reviewed their own AI-written capstone before trusting it, and it caught a real bug I also have. My
`capstone_flow.py` happily reruns with an existing run id: it picks 6 unused tickets, rewrites the same
`ticket_issue_AI_<date>_<run>.csv`, and that overwrites the run's `validated/` file and orphans its first 6 decisions
(their finding C1). They refuse a used run id. Their SQL is also stricter than mine: OVERLAP counts distinct
(decision, rule, amount), the over-refund check sums APPROVEs per ticket, and every query has a 14-day partition
window instead of scanning the whole history. I'm taking all of that into my own backlog.
