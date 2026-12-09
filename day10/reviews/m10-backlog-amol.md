# Part B · Improvement backlog

Participant: `amol`

| # | Item | Source | Area | Effort | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search -> offer -> PNR -> ticket issue), replacing the seeded booking | scope | integration | L | yes |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | yes |
| 3 | Reviewer decision written back (approve / reject a MANUAL_REVIEW), so open reviews close and settlement updates | self (HITL) | human review | M | yes |
| 4 | Per-PNR trace on the batch side: the processor logs the PNR's correlation id per record, or a PNR -> file lookup | self (trace note §1) | traceability | S | no |
| 5 | Replay with a guard: refuse events older than the 90-day idempotency TTL, so a replay never becomes a re-decision | self (trace note §3) | idempotency | S | yes |

**From workshop to production, the three changes I'd make first:**
1. Separate dev and prod accounts, with deploys only from CI/CD (sam deploy from a pipeline, not a laptop).
2. SLOs with alarms: decision latency p99, DLQ depth = 0, R-NOMODEL rate. Each alarm gets a runbook line.
3. A scoped IAM role per function, plus a replay role that can only send to the events queue.

**The prompt that worked best this course, and why:** the one that gave the docstring as the spec, the test command
to pass, and "don't log payload fields". It had context, a constraint and a check. The output could be verified by
running the tests, not by reading it and hoping.
