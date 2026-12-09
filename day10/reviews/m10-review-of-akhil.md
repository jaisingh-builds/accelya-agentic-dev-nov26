# Part B · Peer review against the production-readiness checklist

Reviewer: `darshan` (AI-assisted with Devin, checked by me)  ·  Reviewed: `akhil`  ·  Their branch: `day10-akhil`  ·
Commit: `b1142c5`  ·  Run reviewed: `akhil-d10-002`

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

> How I reviewed: from the branch only (code, SQL, `day10/design/m10-trace-akhil.md`, the walkthrough, and
> `day9-akhil` for row 8). His sandbox was not reachable. The one thing I ran myself was his helper test suite, from a
> clean copy of his commit: `python day10/capstone/test_capstone.py` → **Ran 4 tests, OK**. Everything else scores
> from what he recorded.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | **2** | Trace note §0 records decide 24/24, risk 23/23, decider 35/35 and determinism 3/3; I re-ran his 4 helper tests (pagination, deadline, archived redelivery, conflicting bodies): 4/4 OK. Seeded booking and projected settlement are stated at the top of the trace note and in minute 0-1. He is also honest about a stopped trial run (`akhil-d10-001`, six high-value tickets) and why he re-ran |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | **2** | Trace note §3: six `refund.duplicate_skipped` with event_id, time and message_id; `replay.py:39-45` hashes full DynamoDB rows and the **content** of every decision object (not just ETag); a 65 s baseline-stability check before the replay and a 90 s wait after (`replay.py:90`). All three fingerprints identical → UNCHANGED. Stronger than mine (I hashed key + ETag + size) |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | **1** | `MessageGroupId=PNR` is kept on the replay. No late / stale event in the run, so R-STALE isn't shown live |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | **2** | Ticket selection uses `Decimal` (`capstone_flow.py:61-70`), every query casts to `decimal(12,2)`, `12_over_refund.sql` also catches negative and unparseable amounts and a currency mismatch: 0 rows before and after the replay. Only APPROVE is deducted; the review (MSUAK4, 55714.99) stays open. Totals: 160265.97 − 103426.23 = 56839.74 ✓. One risk, see fix 2 |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | **2** | `11_reconcile.sql`: full outer join, counts distinct decision_ids and outcome variants, and separates OVERLAP from DUPLICATE_EMISSION. All six OK (receipts 1 → 2 after replay, emissions 1). `verify.py` also checks the six expected event IDs from the run record, so an event missing from both tables would be caught |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | **2** | Trace note §1: 5W77ZV traced m4 13:04:40 → m5 13:05:09 → m8 `batch.archived` / `inference.scored` / `refund.decided` 13:05:58, one prefix `akhil-d10-002`, 53 rows. He is clear that the batch side is file-level. (The raw trace output isn't committed, see fix 1) |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | **1** | The flow stops on every failed step and the replay refuses conflicting archived bodies (tested). No poison event, no R-NOMODEL and no DLQ counts recorded for this run |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | **2** | `day9-akhil`: `m9-lab1-akhil.md` gives every threshold a fact (e.g. 5 × 180 s = 900 s to the DLQ, so `oldest-message-age` > 300 s fires ~10 min earlier; the inference-error threshold allows for 5-8 s cold starts against a 2 s timeout); commit "dashboard 6/6 alarms 4/4" |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | **1** | Events carry only synthetic name/email, and his walkthrough says never to show payloads on screen. But no logging-contract check (`check_logs.py`) is recorded for this run, and the given managed policies (`AWSLambdaBasicExecutionRole`) are unchanged |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | **1** | Trace note line 7: "No cleanup was run", and the trial run's batch / task artifacts were left in place. No cleanup output on the branch |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | **1** | `15_open_reviews.sql` lists MSUAK4 R-HIGHVALUE 55714.99. Nothing shows the notification reached the review inbox (no `inbox.py` output or delivery metric) |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | **1** | Walkthrough minute 4-5: the first AI version picked six high-value fares (no model-scored approvals), so he rejected it and changed the selection. Good example. But he says the prompt / output history is in the chat, not committed |

**Total:** `18 / 24`  ·  **Verdict:** ready after fixes

**The three most important fixes** (these go straight into their backlog):
1. **Commit the evidence, not just the summary.** The trace note is careful (times, query IDs, hashes), but the raw
   outputs live in git-ignored `day10/runs/akhil-d10-002/`, so a reviewer can't check a single line after the sandbox
   is gone (his own walkthrough says so). Commit the trace, query, test, alarm and DLQ outputs with their commands.
2. **One decision per ticket in the settlement queries.** `13_projected_settlement.sql` and `14_settlement_totals.sql`
   join `SELECT DISTINCT ticket_number, currency, decision, refund_rule_id, refund_amount` from all decisions of the
   run. A second, different decision for the same ticket (an R-CONFLICT record, or an R-DUPREFUND on a second
   cancellation) gives two rows, so the ticket's fare is counted twice in `gross` and `projected_net`. Filter on
   `decision_id = event_id` and take the latest decision per ticket. `15_open_reviews.sql` has the same gap: a review
   that was later closed would still be listed.
3. **Show the unhappy paths and finish the lab.** Record a poison → DLQ trail, an R-NOMODEL fallback, the DLQ counts,
   the review-inbox delivery and a logging-contract check (earlier days are fine if the output is committed). Run Lab 5
   cleanup, including the stopped trial run, and commit its output.

**One thing they did better than you:** the replay proof. He hashes the content of every decision object and every full
DynamoDB row, checks that the baseline is stable for 65 s before replaying, and has unit tests for the replay edge
cases (archived redelivery, conflicting bodies). My fingerprint used S3 key + ETag + size, and my replay has no tests.
