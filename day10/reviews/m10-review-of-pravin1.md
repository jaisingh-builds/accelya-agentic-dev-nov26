# Part B · Peer review against the production-readiness checklist

Reviewer: `dc`  ·  Reviewed: `pravin1`  ·  Their branch: `origin/day10-pravin1`  ·  Commit: `62bf8bf` (m10 part A: pravin1)

Score each line 0 (missing), 1 (partly, or claimed without evidence), 2 (shown, with evidence). Evidence = a file:line,
a command output, an alarm, a query result. "They said so" scores 1 at most.

**What I reviewed** (after `git fetch origin` on 2026-12-09): their trace note `day10/design/m10-trace-pravin1.md`
(run `pravin1-d10-001`, PNR `WK3DEG`), `day10/capstone/capstone_flow.py`, `replay.py`, `sql/11-15`, and `day9/template.yaml`
(commit `35358d9`, carried on the day10 branch). **Tests re-run by me** on a detached worktree of `62bf8bf`:

| Suite | Result |
|---|---|
| `day10/tests/run_tests.py` | determinism 3/3 -> DETERMINISTIC |
| `day9/tests/run_tests.py` | dashboard 6/6, alarms 4/4 -> READY TO DEPLOY |
| `day8/tests/run_tests.py` | decide 24/24, risk 23/23, decider 35/35 (but `day8/` on their branch is identical to `main`: the given code, not their own Day 8 work) |
| `day7/tests/run_tests.py` on `day7-pravin1` | decide 24/24, decider 18/18 |

Branches: `day8-pravin1` has no own commits; `day9-pravin1` has `35358d9` (m9 lab2) only, no Lab 1, 3, 4 or 5 files.

| # | Area | Check | Score | Evidence |
|---|---|---|---|---|
| 1 | Correctness and scope | Golden tests 24/24, 23/23, determinism 3/3; their claims match their evidence (seeded / projected said out loud) | 2 | All re-run by me (table above). Trace note says "projected settlement" and plants one high-value fare on purpose (Lab 1); `capstone_flow.py` validates the CSV against `validation_rules.json` before upload |
| 2 | Idempotency | A replay: all N outcomes counted, then idempotency, tickets and decisions unchanged | 2 | Trace §3: 6/6 `refund.duplicate_skipped`, fingerprints `350b6198d404c6f0` / `8762a3e09d2d3dc3` / `2641a85810ea5b6f` identical, waited for all 6 then one Firehose buffer. `replay.py` returns INCOMPLETE, not UNCHANGED, if an outcome is missing (good). Caveat: fingerprint is whole tables, see fix 2 |
| 3 | Ordering | Per-PNR order: FIFO group = PNR; a stale event is R-STALE and never moves the ticket | 1 | MessageGroupId = PNR in both flow and replay; R-STALE covered by decide 24/24. But `replay.py` `send()` sends in `sorted(events.items())` = event_id order, not `(pnr, cancellation_timestamp, event_id)` (REFERENCE_ARCHITECTURE hop 10): two cancellations of one PNR could be replayed out of time order. Not visible in this run (one event per PNR) |
| 4 | Money | DECIMAL end to end; over-refund query 0 rows; only APPROVE moves money | 2 | `CAST(... AS DECIMAL(12,2))` in 12-15; `Decimal` in the flow; 12 = 0 rows; 13/14 deduct APPROVE only, review held (net 56839.74 = 1124.75 SAVER residue + 55714.99 under review, their own decomposition). Caveat on `arbitrary()`, see fix 3 |
| 5 | Reconciliation | every event ID of the run OK in their reconciliation (none MISSING / EXTRA / OVERLAP), or each explained | 2 | 11: 6 OK before, 6 OK after replay (2 deliveries, 1 record each); FULL OUTER JOIN on event_id, not counts; `queues.sh` all 0 quoted. Caveat: OVERLAP = `count(*) > 1` also fires on a Firehose at-least-once duplicate line (false alarm, not a miss) |
| 6 | Traceability | One PNR traced from CloudWatch alone with one correlation_id prefix | 2 | Trace §1: WK3DEG hops 1-5 with times, log groups and `pravin1-d10-001-{batch,job,WK3DEG}`; all six PNRs listed with decision and rule |
| 7 | Failure paths | Poison -> DLQ with a trail; timeouts -> R-NOMODEL; every DLQ count has a disposition | 1 | DLQs 0 explained for this run; Day 6 "dlq redriven" claimed (`f446533`). No Day 8 Lab 5 (R-NOMODEL) or Day 9 Lab 3 incident note on any branch: ask to see it live |
| 8 | Observability | Alarms with runbook lines and thresholds from facts (Day 9 branch; `alarms.py` today) | 2 | `day9/template.yaml`: 4 alarms, each with a runbook `AlarmDescription`, explicit `TreatMissingData`; the inference-rate threshold is argued from a fact (5 of 8 cold calls = 62.5% in one bucket -> >50% for 2 of 2). Checker 4/4 re-run. No `m9-lab1-pravin1.md` thresholds file, the reasoning is in template comments |
| 9 | Security | Least privilege: no managed policies where a scoped one works; no PII in logs or decisions | 1 | No PII: flow prints identifiers only, synthetic agency IATA, model never sees names. But no Day 9 Lab 4 IAM review or `AWSLambdaBasicExecutionRole` fix on a branch |
| 10 | Cost | Every WATCH line decided (Day 9); retention set; nothing left running after cleanup | 0 | No Day 9 cost review on a branch. Day 10 code adds cost risk: no `ingest_dt` / `settlement_date` predicate in 11-15 (scans all history), `replay.py` lists and reads the whole `archive/` prefix |
| 11 | HITL | Reviewer channel: MANUAL_REVIEW reaches a person; open reviews listed (their query) | 1 | 15 lists MSUAK4 R-HIGHVALUE 55714.99. But it lists every MANUAL_REVIEW record ever, not "latest decision is MANUAL_REVIEW", and has no age / 24 h SLA (REFERENCE_ARCHITECTURE H2); `inbox.py` (the person's channel) not shown |
| 12 | AI use | Prompts and outputs kept; one AI output they rejected and why | 1 | Day 7 Lab 1 HITL design note (`4fc6dae`). No Day 10 HITL review or rejected-output note on the branch: ask in the circle |

**Total:** `17 / 24`  ·  **Verdict:** ready after fixes

**The three most important fixes** (these go straight into their backlog):
1. **Re-run guard in `capstone_flow.py`.** Running `--run pravin1-d10-001` a second time the same day picks 6 NEW tickets
   (used ones are scanned out) but writes the SAME raw key `ticket_issue_AI_<today>_<run>.csv`, then finds the OLD
   manifest at once and reports step 2 as passed; 12 tickets now share one correlation prefix, so 11-15 mix two runs.
   The `finally:` block also overwrites `day10/runs/<run>.json` even when the re-run fails. Fix: refuse when
   `day10/runs/<run>.json` exists or `HeadObject` on the raw key succeeds; write the record only on success or to a new name.
2. **Bound and scope by the run.** Add a 14-day `ingest_dt` / `settlement_date` predicate to 11-15 (partition
   projection then prunes); in `replay.py` read only `archive/ingest_dt=<run date>` (and the next day), and fingerprint
   only the run's keys (BatchGetItem on its event_ids / ticket_numbers, its lines in `decisions/`), not full scans of
   both tables and every `decisions/` object. Today any other traffic during the replay (another run, Day 9 traffic)
   turns the verdict CHANGED, and the cost grows with the history.
3. **One decision per ticket, chosen deterministically.** 13 and 14 use `arbitrary()`: if a ticket ever has two
   decisions (exactly the post-TTL R-DUPREFUND / R-DUPPENDING case their own §3 describes) settlement picks one at
   random. Use `max_by(..., cancellation_timestamp || '|' || event_id)`; make 15 "latest decision = MANUAL_REVIEW" with
   `age_hours` and `over_sla` (24 h, H2); add the cumulative check to 12 (SUM of APPROVE refunds per ticket > fare,
   REFERENCE_ARCHITECTURE hop 8).

Smaller: replay send order `(pnr, cancellation_timestamp, event_id)` and dedup id `rp-<run>-<event_id>` (hop 10);
`--tag r1` re-used within 5 min is silently de-duplicated by SQS and ends INCOMPLETE, so derive the tag from the time;
11's OVERLAP on `count(DISTINCT decision||rule||amount) > 1` so a Firehose duplicate line isn't an OVERLAP; push the
Day 8 Lab 5 and Day 9 Lab 1, 3, 4 and 5 files that are missing from every branch.

**One thing they did better than you:** the "where is the trace thinnest" answer. I said keep the batch side
file-level and join in Athena; they kept that for validated rows but proposed per-record log lines for the
quarantined and flagged records only: the exceptions someone has to chase at 3 a.m. are traceable from CloudWatch
without paying per-row log ingestion for the millions that are fine. Their §3 is also sharper than mine: it names the
concrete failure (an EXTRA R-DUPREFUND decision that query 11 would show as OVERLAP).
