# Part B · Peer review against the production-readiness checklist

Reviewer: `dc`  ·  Reviewed: `pravin1`  ·  Their branch: `day10-pravin1` (not on origin at prep time)  ·  Commit: `<short sha: fill in the circle>`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

**Branch evidence gathered before the circle** (after `git fetch origin` on 2026-12-09; re-check live, it may have moved):

| Branch | Own commits on top of main | What it shows |
|---|---|---|
| `day6-pravin1` | `707e6a6` m5 lab4 (unmatched remittance query, settlement recon view) · `f446533` m6 lab2-4 (schema 30/30, consumer 14/14, DLQ redriven) | Day 5-6 done, DLQ redrive claimed |
| `day7-pravin1` | `4fc6dae` m7 lab1 (direct consumer vs orchestrator) · `89b5aad` m7 lab2-3 | **Re-run by me:** `day7/tests/run_tests.py` on their branch -> `decide 24/24, decider 18/18 -> READY TO DEPLOY` |
| `day8-pravin1` | none (tip = main `b85821f`) | no Day 8 work pushed |
| `day9-pravin1` | none (tip = main `b85821f`) | no Day 9 dashboard, alarms or Lab 1 thresholds pushed |
| `day10-pravin1` | not on origin | capstone not pushed yet |

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | | Pre-circle: Day 7 24/24 + 18/18 re-run on `day7-pravin1` (verified). Day 8 (23/23) and determinism 3/3: not on a branch, so ask them to run them live. |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | | |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | | Pre-circle: `day7-pravin1` decide 24/24 includes the R-STALE case. Ask for their replay's MessageGroupId. |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | | |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | | |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | | |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | | Pre-circle: `f446533` claims "dlq redriven" (Day 6). No Day 8 branch, so R-NOMODEL evidence must be shown live. |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | | Pre-circle: `day9-pravin1` has no own commits, so there are no m9 alarms or Lab 1 thresholds on the branch; `alarms.py` today shows the m8 three at most. |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | | |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | | Pre-circle: no Day 9 branch, so no cost review on a branch. |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | | |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | | Pre-circle: `4fc6dae` has a Lab 1 HITL design note (Day 7). |

**Total:** `__ / 24`  ·  **Verdict:** ready / ready after fixes / not ready

**The three most important fixes** (these go straight into their backlog):
1.
2.
3.

**One thing they did better than you:**
