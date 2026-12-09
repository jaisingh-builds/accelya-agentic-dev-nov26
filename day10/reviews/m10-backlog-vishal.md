# Part B · Improvement backlog (after the trainer critique)

Participant: `vishal`

> DRAFT before the critique: items 3-7 are my own findings from the run. Add the circle's and the trainer's top
> points as new rows (Source = "peer: <id> row <n>" / "trainer"), then re-order by "Before production?".

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | Yes: the chain starts at a seed today |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | Yes: settlement is projected, not matched |
| 3 | R-NOMODEL right after warm-up: 2 of 6 scorings hit `ReadTimeoutError` at 2000 ms (GEL975, CVMQ9S), giving 2 of 3 open reviews that are infrastructure noise. Set the timeout from measured p99 `ModelLatency`, keep warm capacity (or serverless with a minimum), and re-score R-NOMODEL decisions once the endpoint is healthy | self (run vishal-d10-001, trace note section 1) | model / HITL | M | Yes: it creates human workload from a cold endpoint |
| 4 | Close the review loop: a person's APPROVE / REJECT on a MANUAL_REVIEW must update ticket state and settlement (e.g. Step Functions task token or a review API). Today reviews stay OPEN forever (query 15) | self (checklist row 11) | HITL / money | M | Yes |
| 5 | Wire 4 → 5 as an event (S3 / EventBridge rule on `validated/` → ECS RunTask, or Step Functions `ecs:runTask.sync`), not a copy inside a script | self (capstone_flow.py step 3) | integration | S-M | Yes: a person running a script is not a pipeline |
| 6 | Run reconciliation (11) and over-refund (12) on a schedule; publish non-OK rows as a metric, alarm to the ops topic with a runbook line | self (checklist rows 5, 8) | observability / money | S | Yes |
| 7 | Decide the idempotency TTL (~90 days today) against the longest allowed replay window, and document it; after the TTL a replay is a NEW decision with today's rules and model | self (trace note section 3) | idempotency | S | Yes (a written decision) |
| 8 | | | | | |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account + CI/CD:** separate dev / test / prod accounts. The pipeline runs the golden suites (decide 24/24, risk 23/23, decider 35/35, determinism 3/3), then `sam deploy` with pinned versions. No hand deploys, and no person with `sqs:SendMessage` on the prod queue (replay becomes its own audited role).
2. **SLOs with alarms from facts:** for example, 99% of cancellations decided within 60 s and a no_model share under 5%. Alarm on error-budget burn instead of on single errors, and give every alarm a runbook line (Day 9).
3. **Continuous reconciliation and data quality:** scheduled reconciliation by event ID, over-refund checks and DLQ disposition, with results kept for audit. Remittance matching turns projected settlement into matched settlement.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass):

> FILL IN with your own: the prompt text (or a link to it in dayN/prompts/), and why it worked.
> A pattern that worked in this capstone: giving the assistant the exact facts (table columns, file names,
> correlation-id format, the six steps from LABS.md), the constraints (DECIMAL money, match by ID, no PII in logs,
> us-east-1), the expected output (a script with a `--dry-run`, status OK/MISSING/EXTRA/OVERLAP), and a test to pass
> (dry run validates 6/6 locally; reconcile 6/6 OK; over-refund 0 rows; replay verdict only after every outcome).
