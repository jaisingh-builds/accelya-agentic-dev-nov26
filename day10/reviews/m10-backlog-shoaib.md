# Part B · Improvement backlog (after the trainer critique)

Participant: `shoaib`  ·  Run: `shoaib-d10-001`  ·  Walkthrough: `day10/reviews/m10-walkthrough-shoaib.md`

Items 1-9 come from my own Labs 1-3 evidence and the walkthrough. **TODO after the circle:** add the peer
reviewers' "three most important fixes" and the trainer's critique points as new rows (or put their names on an
existing row's Source), then re-rank.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | yes - the decider trusts `bookings.json` as truth (R-FAREMISMATCH, R-HIGHVALUE base) |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | yes - today's net 86483.50 INR is a projection, not money received |
| 3 | Queue resource policy on the refund events FIFO: deny `sqs:SendMessage` unless the principal is the API Gateway integration role or the replay task role. Today any principal in the account with `sqs:SendMessage` can inject an event that skips API validation (my replay did, as the sandbox user) | self (checklist row 9; walkthrough Q "who can send to the queue") | security | S | **yes - first** |
| 4 | Reviewer outcome record: a person's APPROVE/REJECT on a MANUAL_REVIEW becomes a new, audited event (H1), so `15_open_reviews.sql` can close reviews and settlement deducts approved ones. Today every MANUAL_REVIEW stays "open" forever (KT9YF9, 77329.50 INR held) | self (checklist row 11, HITL) | HITL / money | M | yes |
| 5 | Replay as the hop-10 Fargate task (`accelya-m10-<id>-replay`) with its own task role (`s3:GetObject` archive/*, `sqs:SendMessage` on the main queue only), sorted `(pnr, cancellation_timestamp, event_id)` as the reference requires. Mine runs from a laptop and sorts by arrival time (same result here: one event per PNR) | self (Lab 3; REFERENCE_ARCHITECTURE hop 10) | idempotency / ordering | M | yes (needed with #3) |
| 6 | Replay horizon guard: refuse archived events older than the 90-day idempotency TTL and point them at correction mode (`refund_correction` events, H6). Past the TTL, 5b finds nothing and the decider re-decides against today's ticket state (a new R-DUPREFUND record) | self (trace note section 3, "what would not survive") | idempotency | S | yes |
| 7 | Per-ticket traceability on the batch side: carry `correlation_id` (or the source event id) as a column through validated/ and curated/, joined in Athena, instead of per-row log lines. Today hops 1-3 prove the file and the job, not the ticket | self (trace note section 1, "thinnest") | observability | M | no - a fast follow |
| 8 | Day 9 alarms deployed with the estate (and paging): today only the 3 m8 queue alarms are live; the 4 Day 9 alarms (inference error rate, container task failed, decider errors, batch failures) live on `day9-shoaib` only | self (checklist row 8) | observability | S | yes |
| 9 | Capstone scripts run in CI on Linux, not on a laptop: on Git Bash, `$LG` arrived as `C:/Program Files/Git/aws/...` and broke the first outcome wait. Fixed by deriving the name from `$L`; CI removes the class of bug | self (Lab 1 failure) | delivery | S | no |
| 10 | *(peer review: ...)* | | | | |
| 11 | *(trainer critique: ...)* | | | | |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account with guardrails:** separate dev, staging and prod accounts under AWS Organizations, with SCPs for region lock (us-east-1), no public S3 and no IAM users. Prod data (PNRs, fares) never reaches a dev account; the replay and correction jobs run only in prod, under their own roles.
2. **CI/CD instead of laptop deploys:** every merge runs the golden tests, determinism 3/3 and the capstone flow against staging (reconcile all OK, over-refund 0 rows, replay UNCHANGED). Then `sam deploy` to prod through a pipeline with a HITL approval (H5), and a decision-diff dry-run for any rule, threshold or model change.
3. **SLOs that page:** e.g. 99 % of cancellations decided within 60 s of the API's 200; 0 messages in any DLQ; open reviews older than 24 h = 0. Each has an alarm with a runbook line and a named on-call owner, and settlement figures are reconciled daily by event ID, not by count.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass):

> TODO - write this yourself; reviewers ask about it. A candidate from Day 10: asking the assistant to read
> `day10/` and the Day 4-8 code *before* writing the capstone. What made it work was the context (AGENTS.md rules,
> the reference architecture, the real decider and validator), the constraints (resource names, Decimal money,
> no payload or amount logging), an expected output per ticket (computed with the decider's own `decide()`, so
> "6/6 as expected" was a real test), and the tests to pass (reconcile all OK, over-refund 0 rows, replay
> UNCHANGED, determinism 3/3). Its weak spot was the part with no offline test - the log wait - which failed
> on the first live run.
