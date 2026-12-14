# Part B · Peer review against the production-readiness checklist

> DRAFT prepared with Claude from chandra's committed files only; scores are confirmed or changed by rohitb before submitting.

Reviewer: `rohitb`  ·  Reviewed: `chandra`  ·  Their branch: `day10-chandra`  ·  Commit: `bb8f612`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

Note on evidence: I did not re-run anything. Where I say "pasted output", the proof is a log or a query result that chandra committed (the zip `day10/design/m10-evidence-chandra-d10-002.zip` holds one log per stage). I read it; I did not check it against AWS. Paths below are under `day10/`.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 2 | Pasted output: `06-local-tests.log` in the zip shows 20 capstone tests OK, decide 24/24, risk 23/23, decider 35/35, determinism 3/3. Seeded and projected are said up front in `design/m10-trace-chandra-d10-002.md:7` and in `reviews/m10-walkthrough-chandra.md:25`. Small flaw: some files still say "Day 10 files remain uncommitted" (`reviews/m10-review-chandra.md:5`) although they are on the branch. |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | `design/m10-trace-chandra-d10-002.md:89-97`: six events each seen as `refund.duplicate_skipped`. Idempotency, ticket and decision tables stay at 6 with the same SHA-256 before and after. Verdict UNCHANGED. Proof JSON is in the zip. Pasted output; I did not re-run it. |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 1 | FIFO queue and redrive shown in `10-powertools-messaging-model.log` (FifoQueue true, maxReceiveCount 5). Group = PNR is stated in `design/m10-trace-chandra.md:32`. No stale-event result is shown. They say this themselves: `reviews/m10-review-chandra.md:28` and `reviews/m10-walkthrough-chandra.md:74`. |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | `capstone/sql/12_over_refund.sql:9` casts to decimal(12,2). `capstone/sql/14_settlement_totals.sql:16` adds only APPROVE. Query 12 returned zero findings (`design/m10-trace-chandra-d10-002.md:79`). Totals are per currency (INR 104924.48 / 11328.93 / 93595.55, line 81). |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | `design/m10-trace-chandra-d10-002.md:78,83` and `design/m10-trace-chandra.md:69-78`: all six event IDs OK before and after replay, listed one by one. `capstone/sql/11_reconcile.sql:22-25` has the MISSING / EXTRA / OVERLAP statuses. Weak spot, which they admit (`reviews/m10-backlog-chandra.md:17`): the SQL has no expected-ID list, so a miss on both sides is found only by a manual compare with the run manifest. |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 1 | RW2DUG is traced with `chandra-d10-002-RW2DUG` (`design/m10-trace-chandra-d10-002.md:61`). But the batch hops use `-batch` and `-job` IDs, and the link to the PNR needs source_key, source_line and the run manifest (same line; `design/m10-trace-chandra.md:52`). So it is not CloudWatch alone. |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | DLQs are empty (`design/m10-trace-chandra-d10-002.md:103`). Offline tests reject bad manifests and missing events (`capstone/test_capstone.py:47,80`). No poison drill and no model-timeout drill (`design/m10-trace-chandra-d10-002.md:104`). Empty queues do not prove the paths work. |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 1 | Three m8 alarms shown OK after the run (`design/m10-trace-chandra-d10-002.md:102`). Logging checker passes on 64 lines. No runbook lines, no threshold reasoning, no alarm fired in a drill. The Day 9 alarms were not part of this run (same line). |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 1 | Positive: masked PNR `ZX****` in the review message, API key from environment only (`design/m10-trace-chandra.md:29`), account IDs redacted in logs, identifier-only app logs. Missing: no IAM review of the deployed roles. They say so (`reviews/m10-review-chandra.md:34`). They also note that the course SAM templates are used as they are. |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 0 | No WATCH decisions, no retention check, and the estate is left running on purpose (`design/m10-trace-chandra-d10-002.md:106`). They also score this 0 (`reviews/m10-review-chandra.md:35`). I agree. |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 1 | Pasted output: SNS goes to the review inbox and the masked R-HIGHVALUE message is seen (`10-powertools-messaging-model.log`). Query 15 lists one open case, ZX3RX5 (`design/m10-trace-chandra-d10-002.md:82`). But no person owns it, no decision is recorded and no resolve workflow exists (`reviews/m10-walkthrough-chandra.md:146`). |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 1 | They disclose AI use and the fare-class self-correction (`reviews/m10-walkthrough-chandra.md:63`). But that was the assistant correcting itself, not chandra rejecting an output. The prompt reflection is generic (`reviews/m10-backlog-chandra.md:28`) and the real prompt and rejection are left blank (`reviews/m10-review-chandra.md:61`). |

**Total:** `15 / 24`  ·  **Verdict:** ready after fixes

The technical lab work (rows 1, 2, 4, 5) is solid and honestly scoped. The gaps are in proof of failure handling, alarms, cost and a person owning the open review.

**The three most important fixes** (these go straight into their backlog):
1. Run and record a poison-event drill and a model-timeout drill. Show the message in the DLQ with its trail, the R-NOMODEL decision, and a disposition for each DLQ count (rows 7, 3). Add one stale-event test that shows the ticket does not move.
2. Give the open R-HIGHVALUE review (ZX3RX5, ticket 098-7700000191) a named owner and a recorded decision. Add the Day 9 alarms with runbook lines and thresholds from facts, and show one alarm firing in a drill (rows 11, 8).
3. Close cost and security: decide each WATCH line, set log retention, review the deployed IAM roles for scoped policies, and clean up the estate after approval (rows 10, 9). Then record chandra's own prompt and one AI output they rejected, with the reason (row 12).

**One thing they did better than you:**
They committed a portable evidence bundle (`day10/design/m10-evidence-chandra-d10-002.zip`) with one log per stage, each with its command, UTC start and end time, and exit code, plus a note that pins the account. They also kept their two failed setup attempts visible (`design/m10-trace-chandra-d10-002.md:44`). A reviewer can check every claim without AWS access. (rohitb to confirm this is better than the evidence in `day10-rohitb`.)
