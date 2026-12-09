# Part B · Improvement backlog (after the trainer critique)

Participant: `darshan`

> Sources: my own evidence (self), the peer review by **akhil** (`day10/reviews/m10-review-of-darshan.md` on
> `day10-akhil`, commit `b1142c5`: 18/24, ready after fixes, fixes F1-F3), and the trainer critique (still to add).
> Items 10-13 are new from the peer review; items 3, 4 and 9 were already on my list and the peer review confirmed them.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | Yes |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | Yes |
| 3 | Replace `AWSLambdaBasicExecutionRole` (`logs:CreateLogGroup/CreateLogStream/PutLogEvents` on `Resource: "*"`, `day4/template.yaml:59`) with an inline policy on the function's own log group ARN; same review for `AmazonECSTaskExecutionRolePolicy` in `day5/template.yaml:109` | self (row 9) + peer akhil F2 | security | S | **Partly done** (branch `day9-darshan`, `m9 lab4`): processor role scoped to `CreateLogStream` + `PutLogEvents` on its own log group, deployed, proven by `new_stream_check.sh`. Decider and ECS task roles: fixes written in `day9/reviews/m9-iam-review-darshan.md`, not yet applied |
| 4 | Day 9 not on my branch: alarms + runbook lines with thresholds from facts, the cost WATCH lines decided, the dashboard. Today only `alarms.py` (3 OK) is evidence for rows 8 and 10 | self (rows 8, 10) + peer akhil F2 | observability / cost | M | **Done**: `day9-darshan` pushed with Lab 1 thresholds, Lab 2 dashboard 6/6 + alarms 4/4 (deployed), Lab 3 note (self-injected), Lab 4 IAM + cost, Lab 5 review |
| 5 | Replay beyond the 90-day idempotency TTL decides again against today's state and pins: build the `--dry-run` decision-diff replay (writes `diffs/` only, never the queue) with the ORIGINAL pins, human-approved before any re-send (H5) | self (Lab 3 "what would not survive") | idempotency | M | Yes |
| 6 | Batch-side trace is file- and job-level: log one identifiers-only line per row **only when it is quarantined or flagged** (`record.routed` with pnr, ticket_number, source_line), so a rejected ticket is traceable from CloudWatch without per-row volume for good rows | self (trace "thinnest") | traceability | S | No (after go-live) |
| 7 | `deploy_estate.sh` races on a fresh account: three parallel `sam deploy --resolve-s3` all try to create `aws-sam-cli-managed-default` (m4, m8 failed `REVIEW_IN_PROGRESS`; a re-run fixed it). Create the artifact bucket stack first, then deploy in parallel; also: the m5 re-run "build FAILED" because `v1` is immutable — skip the build when the tag exists | self (Lab 0) | delivery | S | Yes (CI/CD) |
| 8 | `day1/scripts/env.sh` forces `AWS_PROFILE=accelya` whenever that profile exists, even with dead keys: fail loudly, or honour an explicit `AWS_PROFILE` already set (I had to work around it with a temporary credentials file) | self | delivery / security | S | Yes |
| 9 | Reconciliation by correlation_id prefix finds the run's events; events that arrive WITHOUT the expected correlation_id (minted `m8-…`) would be invisible to `11_reconcile`. Add a second key: the run's `event_id` set from the ticket-issue file / run record | self (row 5) + peer akhil F3 | reconciliation | S | Yes |
| 10 | **`float` in `capstone_flow.py`** (lines 77, 85, 151-152): the ticket picker and the expected-outcome helper compute refund and threshold in float with no ROUND_HALF_UP, so my "Decimal end to end" claim is not true for the test harness. Akhil's example, which I checked: `float('66666.66') * 75 / 100 = 49999.995` (below 50000, expected APPROVE) but Decimal half-up gives `50000.00` (R-HIGHVALUE). The deployed decider and the queries are Decimal and the run's numbers are right, but the harness could predict the wrong outcome at the threshold. Fix: Decimal + quantize before the comparison, float only for the model features, and a boundary test | peer akhil F1 (row 4) | money | S | **Done**: Decimal + ROUND_HALF_UP in `refund_amount()` / `expected()`, 8 boundary tests in `day10/capstone/test_capstone_flow.py` (8/8 OK); same 6 tickets and expected outcomes as the committed run |
| 11 | Replay fingerprint for `decisions/` uses S3 key + ETag + size, not a hash of each object's content (Akhil's replay does both rows and content) | peer akhil (row 2) | idempotency | S | **Done**: `prefix_fingerprint()` now hashes each object's downloaded content (key, size, sha256); 5 tests in `day10/capstone/test_replay.py` (5/5 OK), incl. same key + same size + different bytes |
| 12 | Package the Lab 5 cleanup output and the final left-overs check as an artifact, so "nothing left running" is evidence, not a claim | peer akhil F2 (row 10) | cost | S | **Done**: `day10/capstone/artifacts/darshan-d10-uh1/cleanup_day9.txt` (left-overs check empty, exit 0) |
| 13 | Unhappy-path evidence on the Day 10 branch: a stale event (R-STALE, ticket unchanged), poison → DLQ → `dlq.observed` trail, model timeout → R-NOMODEL, and reconciliation tests for missing-from-both, conflicting decision copies and a changed payload under the same event_id. Earlier-day evidence is fine if it is committed and pinned | peer akhil F3 (rows 3, 7) | failure paths | M | **Mostly done**: `day10/capstone/unhappy_paths.py` + `artifacts/darshan-d10-uh1/` 6/6 PASS: R-STALE with the ticket unchanged, poison → 5 × BookingNotFound → DLQ with the alarm timings, a live R-NOMODEL. Still open: reconciliation SQL tests for missing-from-both and a changed payload under the same event_id |
| 14 | _Trainer critique (Jai Singh): to add. Not on GitHub as of 2026-12-09: the trainer's commits are course material and given solutions only_ | trainer | | | |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account + CI/CD with the HITL gate built in:** dev / staging / prod accounts; every stack deployed by a
   pipeline (not a laptop), the golden tests, determinism 3/3 and `check_logs.py` as required checks, and the H5
   decision-diff report attached to any change of rules, reference data or model before the `live` alias moves.
2. **Least privilege everywhere and IAM SigV4 instead of API keys:** scoped policies only (backlog #3), the queue
   policy that denies any sender except the API integration role and the replay task role, WAF on the API.
3. **SLOs with alarms that page:** decision latency p99, DLQ depth = 0, oldest message age, R-NOMODEL rate, open-review
   age (H2 > 24 h) — each with a runbook line and a threshold taken from the load tests, wired to on-call.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass):
Day 7 Part A (`decide()`): it gave the **specification as the docstring** (order, first match wins), the **constraints**
(Decimal + ROUND_HALF_UP, compare `(cancellation_timestamp, event_id)`, no clock / AWS / logging, don't mutate inputs),
and a **test to pass** (24 golden cases it was forbidden to edit). The result passed 24/24 on the first run and stayed
pure. The prompts that worked worst had no executable check (e.g. architecture variants, Day 2): those needed a human
review to find the gaps that a test would have caught at once.
