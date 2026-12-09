# Part B · Improvement backlog (after the trainer critique)

Participant: `darshan`

> DRAFT before the review circle. Items 3-9 are self-identified from my own evidence; add the peer-review and trainer
> items (and re-rank) after 12:35.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | Yes |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | Yes |
| 3 | Replace `AWSLambdaBasicExecutionRole` (`logs:CreateLogGroup/CreateLogStream/PutLogEvents` on `Resource: "*"`, `day4/template.yaml:59`) with an inline policy on the function's own log group ARN; same review for `AmazonECSTaskExecutionRolePolicy` in `day5/template.yaml:109` | self (checklist row 9) | security | S | Yes |
| 4 | Day 9 not on my branch: alarms + runbook lines with thresholds from facts, the cost WATCH lines decided, the dashboard. Today only `alarms.py` (3 OK) is evidence for rows 8 and 10 | self (rows 8, 10) | observability / cost | M | Yes |
| 5 | Replay beyond the 90-day idempotency TTL decides again against today's state and pins: build the `--dry-run` decision-diff replay (writes `diffs/` only, never the queue) with the ORIGINAL pins, human-approved before any re-send (H5) | self (Lab 3 "what would not survive") | idempotency | M | Yes |
| 6 | Batch-side trace is file- and job-level: log one identifiers-only line per row **only when it is quarantined or flagged** (`record.routed` with pnr, ticket_number, source_line), so a rejected ticket is traceable from CloudWatch without per-row volume for good rows | self (trace "thinnest") | traceability | S | No (after go-live) |
| 7 | `deploy_estate.sh` races on a fresh account: three parallel `sam deploy --resolve-s3` all try to create `aws-sam-cli-managed-default` (m4, m8 failed `REVIEW_IN_PROGRESS`; a re-run fixed it). Create the artifact bucket stack first, then deploy in parallel; also: the m5 re-run "build FAILED" because `v1` is immutable — skip the build when the tag exists | self (Lab 0) | delivery | S | Yes (CI/CD) |
| 8 | `day1/scripts/env.sh` forces `AWS_PROFILE=accelya` whenever that profile exists, even with dead keys: fail loudly, or honour an explicit `AWS_PROFILE` already set (I had to work around it with a temporary credentials file) | self | delivery / security | S | Yes |
| 9 | Reconciliation by correlation_id prefix finds the run's events; events that arrive WITHOUT the expected correlation_id (minted `m8-…`) would be invisible to `11_reconcile`. Add a second key: the run's `event_id` set from the ticket-issue file / run record | self (row 5) | reconciliation | S | Yes |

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
