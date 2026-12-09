# Part B · Peer review against the production-readiness checklist

Reviewer: `darshan`  ·  Reviewed: `ganesh`  ·  Their branch: `day10-ganesh`  ·  Commit: `a1c6344`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

> Reviewed from the branch only (their committed artifacts in `day10/capstone/artifacts/ganesh-d10-001/`, code and
> SQL): their live estate was in another sandbox and is gone. Anything that needed the live estate scores from the
> committed evidence.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | **1** | Determinism 3/3 is shown (`10_determinism.txt`) and seeded / projected is said out loud (trace §"Design notes", backlog 1-2). But no 24/24 / 23/23 output is committed, and claims and evidence disagree: `MANIFEST.json` marks `08_dlq_counts`, `09_inbox` and `10_determinism` **FAILED** while the files have content (when were they produced?); `HITL_REVIEW-capstone_flow.md` claims "6 tickets … manifest balanced", coverage of "R-RISK, R-HIGHVALUE" and 15/15, but the run produced 5 validated + 1 quarantined and no R-RISK / R-HIGHVALUE |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | **2** | `01_trace_full.txt`: 6 × `refund.duplicate_skipped` for `ganesh-d10-001-replay-*` at 18:19; trace §3: idem 6 / tickets 6 / decision lines 6 before and after → UNCHANGED. Weakness: the "unchanged" check is `scan Select=COUNT` (`replay.py:65`) — a count can't see an item that was overwritten (e.g. `emitted` flipped, `version` bumped); a hash or diff would |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | **1** | `MessageGroupId=pnr` on the replay (`replay.py:200`) and via the API mapping. No stale event in the run (one cancellation per PNR), so R-STALE is not shown today |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | **2** | `Decimal(...).quantize(..., ROUND_HALF_UP)` in `capstone_flow.py:149,364`, `CAST(... AS DECIMAL(12,2))` in all SQL; `04_q12_over_refunds.txt` 0 rows; q13/q14 deduct only `decision = 'APPROVE'`; SAVER 75 % of 3528.00 = 2646.00 (`05_q13`). Risk: q13/q14 JOIN every decision record of the run, so a Firehose duplicate copy or a second decision for the same ticket (R-DUPREFUND) would double `SUM(fare_amount)` in q14 |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | **2** | `03_q11_all_decided.txt`: 6 rows, all OK, decision_count 1, matched by `event_id` (not count). Gaps in `11_all_decided.sql`: it is a LEFT JOIN from `archive`, so an **EXTRA** decision (no archived event) can never appear; `COUNT(*)` of decision records turns an identical Firehose re-delivery into a false OVERLAP; and the 6th ticket (R-UNKNOWN) was never issued — explained well in the trace |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | **2** | `02_trace_pnr_WK3DEG.txt`: `batch.archived` → `inference.scored` → `refund.decided`, one prefix; `01_trace_full.txt` 64 rows across m4 / m5 / m8 with `-batch` / `-job` / `-<PNR>` suffixes; the thin batch side is discussed honestly |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | **1** | DLQs 0/0/0 (`08_dlq_counts.txt`, but marked FAILED in the manifest). No poison / DLQ trail and no R-NOMODEL shown on this branch for this run |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | **1** | `08_alarms.txt`: 3 alarms OK. Dashboard widgets added in `day9/template.yaml` on THIS branch, but no `day9-ganesh` branch on origin and no runbook lines / threshold rationale found |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | **1** | Good: the log helper drops `passenger_name`, `contact_email`, `fare_amount` (`capstone_flow.py:57`); events carry no PII (`:349`); inbox PNR masked (`09_inbox.txt`). Not addressed: `AWSLambdaBasicExecutionRole` (`logs:*` on `"*"`) in `day4/template.yaml` and `AmazonECSTaskExecutionRolePolicy` in day5 are still managed policies |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | **1** | Athena workgroup 100 MB cut-off and m4 retention 14 days (given). No Day 9 WATCH decisions committed; cleanup not evidenced on the branch |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | **2** | `09_inbox.txt`: `decision=MANUAL_REVIEW refund_rule_id=R-UNKNOWN pnr=LB****` on the review inbox; `07_q15_open_reviews.txt` lists it with its correlation_id |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | **2** | `day10/capstone/ai_prompts.md`: 3 prompts, a rejected SQL (json_extract vs json_extract_scalar, `=` vs `LIKE`, `IF()`), a rejected asyncio design, with reasons. One inconsistency: Prompt 2 says they added `$.correlation_id = "{replay_prefix}*"` to the filter, but `replay.py:240-242` filters on message names only and matches the prefix locally (which is the version that works) |

**Total:** `18 / 24`  ·  **Verdict:** ready after fixes

**The three most important fixes** (these go straight into their backlog):
1. **Make the evidence match the claims.** Regenerate the three artifacts `MANIFEST.json` marks FAILED (or fix
   `collect_artifacts.py`), commit `day7/day8 run_tests.py` output for 24/24 and 23/23, and correct
   `HITL_REVIEW-capstone_flow.md` (5 validated + 1 quarantined, no R-RISK / R-HIGHVALUE in this run, 15/15 → re-score).
2. **Check every row against `day4/.../validation_rules.json` before uploading, and pick tickets per run.** The flow
   hard-codes 6 tickets (`capstone_flow.py:117-121`) including fare class `Z`, which Day 4 quarantines (R-12); the lab
   asks for the rule check first. Hard-coded tickets also collide on the next run (ticket-state → R-DUPREFUND). Pick
   unused tickets from `$TICKETS` and include a real high-value fare for the MANUAL_REVIEW story.
3. **Harden the queries and the replay proof.** q11: FULL OUTER JOIN `archive` ⋈ `decisions` so EXTRA is possible, and
   count distinct outcomes (not records) so a Firehose re-delivery isn't OVERLAP; q13/q14: one primary decision per
   ticket (`decision_id = event_id`, deduplicated) before summing; replay: fingerprint with a hash over items /
   objects, not `Select=COUNT`, and judge only after a Firehose flush.

**One thing they did better than you:** the evidence is packaged — `collect_artifacts.py` writes every command's output
into `day10/capstone/artifacts/<run>/` with a `MANIFEST.json`, so a reviewer can score the branch after the sandbox is
gone. My evidence lives in my trace note and the (git-ignored) `day10/runs/` reports, which a reviewer can't re-read
from the branch. Also a better story: the never-issued R-UNKNOWN ticket shows the pipeline coping with a cancellation
for a ticket that settlement never saw.
