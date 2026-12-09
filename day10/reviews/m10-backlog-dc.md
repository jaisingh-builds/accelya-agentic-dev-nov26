# Part B · Improvement backlog (after the trainer critique)

Participant: `dc`

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | yes |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | yes |
| 3 | A queue policy on `refund-events.fifo` that allows `sqs:SendMessage` only from the API role and a dedicated replay role. Today it has none, so any principal in the account with an IAM grant can bypass the API key and the schema (`day8/template.yaml`: only the review and ops inboxes have policies) | self (walkthrough Q "who can send to the queue") | security | S | yes |
| 4 | Stop a cold model endpoint from turning a wave into manual reviews: day9 run `dc-d9-001` had 7 of 8 `inference.failed`, so they fell back to R-NOMODEL. Options: a scheduled warm-up, a minimum instance count, or one bounded retry inside the 30 s budget. Measure it on the dashboard's no_model line | self (Day 9 Lab 2 evidence) | failure paths / cost | M | yes |
| 5 | A CI/CD pipeline with a pinned Python 3.12 build image for `sam build`. Every deploy this course used a hand-written package/deploy workaround, because the laptop had no 3.12. The code version on a stack should come from the pipeline, not a laptop | self (Days 6-10 deploys) | delivery | M | yes |
| 6 | Make "replay after the idempotency record is gone" safe: replay re-decides with today's rules and model. Either keep idempotency for the full replay window, or add a replay mode that refuses events whose stored `pins` differ from today's (and alarm on it) | self (m10 trace note, section 3) | idempotency | M | yes |
| 7 | | trainer | | | |
| 8 | | peer review (`pravin1` on me) | | | |
| 9 | Batch side of the trace is file-level (`<run>-batch`, `<run>-job`). Document the Athena join (`curated_tickets.source_key` + `ticket_number` -> decision) as the per-PNR trace instead of per-row log lines | self (m10 trace note, section 1) | traceability | S | no |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account:** separate dev / staging / prod accounts under one organisation, with SCPs (region lock, no public S3) instead of trusting each template. This course alone used five throwaway sandbox accounts.
2. **CI/CD:** a pipeline (backlog #5) that runs the golden tests, the logging-contract check and the Day 9 checker on every PR, then `sam build` + deploy with the commit as `CodeVersion`. No laptop deploys, and every stack is pinned to a reviewed commit.
3. **SLOs on the money path:** for example, 99% of cancellations decided within 60 s and 0 events in a DLQ older than 1 h. The Day 9 alarms become SLO burn alerts, and the no_model rate gets a budget.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass): `<dc: your call>`
