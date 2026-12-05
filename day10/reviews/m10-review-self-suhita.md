# Part B · Production-readiness checklist, applied to MY OWN capstone (pre-fill for the peer circle)

Reviewer: `suhita` (self)  ·  Reviewed: `suhita`  ·  Their branch: `day10-suhita`  ·  Commit: _fill in the short sha after the final commit_

This is a **self-assessment**. The peer review of someone else is done in the room, on a copy of
`m10-readiness-review.template.md` named `m10-review-of-<their-id>.md`. A self-score is a claim, not evidence: when a
peer scores me, their number replaces mine. I scored strictly: "claimed without evidence" is 1 at most.

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence).

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 1 | Determinism 3/3 run today (before and after the flow). The 24/24 (decide) and 23/23 (risk) results are from Days 7-8 and I have not rerun them on this branch today. Scope (seeded booking, projected settlement, no model endpoint) is stated in `design/m10-trace-suhita.md` |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | `replay.py`: 6 sent, `refund.duplicate_skipped` 6/6, fingerprints identical (6/6/6, same hashes) before and after. Run twice; first run's `NOT PROVEN` was a bug in my verdict code, fixed (trace note, section 3) |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 1 | FIFO group = PNR in the API integration (`day8/template.yaml`) and in `replay.py`. `R-STALE` is covered by the Day 7 decide tests, but this capstone run sent one event per PNR, so no stale event was exercised today |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | Query 12: 0 rows. Decimal in `decide()`, string amounts in the records, `DECIMAL(12,2)` in every query; three SAVER refunds hand-checked to the cent (trace note, section 2). Projection subtracts only APPROVE (query 13); MANUAL_REVIEW stays in `awaiting_review` |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | Query 11: 6 event IDs, 6 `OK`, 1 decision each, matched by ID; rerun after both replays: still 6 `OK` |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 2 | `insights.py trace 30 --run suhita-d10-001` and `... -BBCJCE`: `file.received` 11:48:08 -> `job.finished` 11:48:41 -> `refund.decided` 11:49:10. The thin spot (hops 1-3 are file-level) is named in the note |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | `queues.sh` today: events queue, DLQ and the processor DLQ all 0, nothing to dispose. The model fallback worked for real (`inference.failed` `ModelNotDeployed` -> `R-NOMODEL`, 5 of 5), but it is a missing endpoint, not a timeout. The poison-to-DLQ trail (Day 7 Lab 4, 7/7) was run in an earlier sandbox account, not reproduced today |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 1 | `alarms.py` today: 3 m8 alarms, 0 in ALARM. My four m9 alarms (thresholds from my Lab 1 note, `run_tests.py` 4/4 on the Day 9 branch) are not deployed in today's account, so row 8 shows the Day 9 branch, not live alarms |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 0 | Not reviewed. The Day 9 Part C fix (replace `AWSLambdaBasicExecutionRole` in `day4/template.yaml` with a scoped log statement) is not done. Positive: events and logs carry identifiers only (no names, no e-mail), and the capstone events omit the optional PII fields. `replay.py` sends to the queue with my own sandbox credentials: an operator path with no separate role |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 0 | Day 9 Part D (`cost_check.py`) not done. Retention: the decider log group is 7 days (labs). Cleanup (`cleanup_day10.sh`) not yet run: the estate is still running |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 1 | Query 15 lists the 6 open reviews with rule and amount (1 `R-HIGHVALUE`, 5 `R-NOMODEL`). I did not check the reviewer inbox queue for the same six messages |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 1 | The first replay verdict (`NOT PROVEN`) I traced to the judge, not the system, and fixed. The prompts themselves are not saved in the repo; the Day 9 prompt file is `day9/prompts/m9-prompts.md` |

**Total:** `14 / 24`  ·  **Verdict:** ready after fixes

**The three most important fixes** (these go straight into my backlog):
1. Rows 9 and 10: do the Day 9 Part C IAM fix and the Part D cost check, with evidence, before anything else.
2. Rows 7 and 8: deploy the m9 alarms in the live account and run the poison-to-DLQ drill again there, so both rows show today's evidence.
3. Rows 1 and 3: rerun the Day 7 and Day 8 test suites on this branch, and add a capstone case with a stale event for one PNR.

**One thing they did better than you:** _to be filled in the room, from the peer I review._
