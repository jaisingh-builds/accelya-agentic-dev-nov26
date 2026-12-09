# Part B · Improvement backlog 

Participant: `snehal`  Date -9th Dec2026

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | Yes: the seeded booking is a stand-in |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | Yes: a projection is not a settlement |
| 3 | Model endpoint cold start vs the decider's time budget. My warm-up: first calls about 6.8 s, then about 0.3 s; the decider gives the model 2,000 ms (`ModelTimeoutMs`). A cold endpoint turns APPROVEs into MANUAL_REVIEW R-NOMODEL. Keep the endpoint warm (scheduled ping or provisioned capacity) and alarm on the R-NOMODEL rate | self (live run) | reliability | M | Yes |
| 4 | Store the reviewer's outcome for MANUAL_REVIEW. `decisions` has no reviewer result, so query 15 can only say "still open" and nothing can close it or measure how long it waited. Add a review-outcome record and an age alert | self (query 15, checklist row 11) | HITL / money | M | Yes |
| 5 | Replay and flow run with my own credentials. The reference architecture lets only the API Gateway integration role and the replay task role send to the queue. Move `replay.py` to the replay task role and run `capstone_flow.py` from a pipeline role | self (`replay.py` sends as my learner user) | security | M | Yes |
| 6 | The enrich job rebuilds the whole curated dataset on every run: the m10 run logged 22 `file.read` lines for one new file. Make it incremental per partition so cost and runtime do not grow with history | self (trace note §1) | scalability / cost | M | Yes |
| 7 | Carry the batch link forward: put `source_key` / `source_line` (or the `<run>-batch` id) into the cancellation and decision records, so one Athena join takes a PNR back to its file, without per-row logging | self (trace note §1, where the trace is thinnest) | traceability | M | No: it shortens triage, it does not change money |
| 8 | `deploy_estate.sh` race in a brand-new account: three parallel `sam deploy --resolve-s3` collided on the managed stack and m4 failed ("aws-sam-cli-managed-default ... CREATE_IN_PROGRESS"). Create that stack first, or deploy one stack first, then the rest in parallel | self (Lab 0) | tooling | S | No |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **CI/CD gate for rules, thresholds and the model.** A change needs the golden tests (24/24, 23/23, 3/3) and the decision-diff report from the reference architecture (H5) on its pull request, reviewed by someone other than the author, before the Lambda alias moves.
2. **Separate accounts for dev and prod, with a queue policy.** Only the API Gateway integration role and the replay task role may `sqs:SendMessage`; nothing else can inject an event that skips validation. This also closes backlog item 5.
3. **SLOs with runbooks.** Turn the alarms that exist (m8: `dlq-not-empty`, `queue-depth`, `oldest-message-age`) into a target such as "every cancellation decided within N minutes", with a runbook line on each alarm and a named owner for the 3 a.m. page.

The prompt that worked best for me was the risk.py feature-scoring prompt (Day 8, file `day8/prompts/m8-prompts.md`). It had all four of the four ingredients: context ("the module docstring is the specification", so the model built from one written source instead of guessing), constraints (Decimal money, math.log1p, UTC timestamps, no mutation of inputs, and no logging, AWS or clock calls), an expected output (exactly four functions returning exactly four feature keys) and a test to pass (the golden cases in `day8/data/risk_cases.json`, run by `day8/tests/test_risk.py` through `day8/tests/run_tests.py`: risk 23/23, with "don't edit the tests").

**AI use:** I drafted this backlog with Devin (an AI assistant) from the evidence of my own run and the course files,
then reviewed and edited it. Items 3 to 8 come from things I saw in my run or in my notes; items 1 and 2 are the two
scope gaps the course names.
