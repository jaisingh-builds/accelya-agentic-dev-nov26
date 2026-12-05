# Part B · Improvement backlog (after the trainer critique)

Participant: `suhita`

This backlog is written from my own evidence (trace note, replay, the gaps I met). The "Source" column says `self`
everywhere because the peer review and the trainer critique take place in the room: **add their points and re-rank after
them.** Effort: S = under a day, M = a few days, L = weeks.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | Yes: the chain starts at a seeded file today |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | Yes: a projection is not a settlement |
| 3 | A scored model path in the sandbox or a stand-in: today no ticket is scored (5 of 6 refunds are `R-NOMODEL`). Grant `sagemaker:CreateModel` or host the model another way, then rerun the capstone and compare the mix | self (replay and queries 13-15) | AI / integration | M | Yes: the fallback is proven, the model path is not |
| 4 | Capacity plan for the review queue: with no model every APPROVE is held (5 reviews for 6 tickets). Size the reviewers for a model-outage day, alert on open-review age, and decide the SLA | self (query 15) | HITL | M | Yes |
| 5 | Make `replay.py` safe to hand to an operator: a dedicated least-privilege role, an audit line per replay (who, run, count), a refusal past the 90-day idempotency horizon, and a `--dry-run` that is the default | self (the horizon is the thing that does not survive a replay) | security / idempotency | M | Yes |
| 6 | Per-PNR trace on the batch side for exceptions only: quarantined and flagged rows log their PNR with a per-row id; accepted rows stay file-level | self (trace note, "thinnest" question) | observability | M | No: a cost/visibility trade-off to decide with the trainer |
| 7 | One-command environment for a new sandbox: `deploy_estate.sh` raced three parallel `sam deploy`s creating the SAM bucket and failed twice (m4, m8). Create the managed bucket stack first, then the three in parallel; keep the caller's profile | self (what actually broke today) | delivery | S | No, but it cost time today |
| 8 | Judge code gets tests too: my replay verdict counted a non-outcome log line and printed NOT PROVEN on a good run. Add a unit test for the verdict function (outcomes in, verdict out) | self | correctness | S | Yes: the proof must not lie in either direction |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. Multi-account split (dev / staging / prod) with the stacks deployed from CI/CD (SAM pipeline) instead of from a laptop with long-term keys; no human holds production credentials.
2. SLOs on the money path (e.g. 99.9 % of cancellations decided within 60 s; zero over-refund; every event ID reconciled within 15 minutes) with the alarms already built on Day 9 tied to those SLOs, and the reconciliation queries run on a schedule instead of by hand.
3. Replace the seeded booking and the projected settlement with the real feeds (backlog 1 and 2), then replay a whole day's archive in staging before go-live.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass): the Day 9 Part A prompt: it named the files, the exact widget and alarm names, the
metric dimensions and the "Runbook -" convention, gave a thresholds file of my own as input, and ended with a test to
run (`run_tests.py`) and the instruction to fix only what the test names. The failure it prevented was a plausible but
wrong template; the test, not the assistant, decided when it was done.
