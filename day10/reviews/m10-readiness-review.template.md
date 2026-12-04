# Part B · Peer review against the production-readiness checklist

Reviewer: `<id>`  ·  Reviewed: `<id>`  ·  Their branch: `day10-<id>`  ·  Commit: `<short sha>`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | | |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | | |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | | |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | | |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | | |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | | |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | | |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | | |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | | |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | | |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | | |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | | |

**Total:** `__ / 24`  ·  **Verdict:** ready / ready after fixes / not ready

**The three most important fixes** (these go straight into their backlog):
1.
2.
3.

**One thing they did better than you:**
