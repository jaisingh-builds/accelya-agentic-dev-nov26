# Part B · Improvement backlog (after the trainer critique)

Participant: `shoaib`  ·  Run: `shoaib-d10-001`  ·  Walkthrough: `day10/reviews/m10-walkthrough-shoaib.md`
Review: `day10/reviews/m10-review-of-shoaib.md` (expert-style review in place of a peer review: **19/24, ready after fixes**)

Sources: **review row N / review fix N** = that review; **scope** = the capstone's stated scope gaps; **self** =
my own Labs 1-3 evidence. No circle or trainer critique took place for this participant, so none are listed.
Ranked: everything marked "yes" before production first, by risk to money and access.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | yes - the decider trusts `bookings.json` as truth (R-FAREMISMATCH, R-HIGHVALUE base) |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | yes - today's net 86483.50 INR is a projection, not money received |
| 3 | Queue resource policy on the refund events FIFO: deny `sqs:SendMessage` unless the principal is the API Gateway integration role or the replay task role. Today any principal in the account with `sqs:SendMessage` can inject an event that skips API validation (my replay did, as the sandbox user) | review fix 1, row 9; self (walkthrough Q "who can send to the queue") | security | S | **yes - first** |
| 4 | Scoped IAM instead of AWS-managed policies: `RefundDeciderRole` (`AWSLambdaSQSQueueExecutionRole`, `AWSLambdaBasicExecutionRole`: `Resource "*"`) gets receive/delete on the one queue ARN and logs on its own log group; the same for m4 `ProcessorRole` and m5 `ExecutionRole`. `iam_review.py`: 5 findings today | review fix 1, row 9 | security | S | yes |
| 5 | Window-safe reconciliation SQL: bound `ingest_dt`/`settlement_date` from the run date (a `{date}` parameter in `athena10.py`) instead of `current_date - 7/14 days`, which makes an older run silently return empty. *The run-exact half is done:* `12/13/14` now match `source_key LIKE '%\_{run}.csv' ESCAPE '\'` instead of `'%{run}%'` (run id `shoaib-d10-00` matched 6 rows before, 0 after; this run's results unchanged) | review fix 2, row 5 | reconciliation / money | S | yes - an empty reconciliation looks healthy |
| 6 | Reviewer outcome record: a person's APPROVE/REJECT on a MANUAL_REVIEW becomes a new, audited event (H1), so `15_open_reviews.sql` can close reviews and settlement deducts approved ones. Today every MANUAL_REVIEW stays "open" forever (KT9YF9, 77329.50 INR held) | review row 11; self | HITL / money | M | yes |
| 7 | Failure paths proven in the capstone: add a poison story (passes the API, `BookingNotFound` in the decider -> 5 receives -> DLQ) and a model-timeout story (expected R-NOMODEL); show `event.dead_lettering`, the DLQ count and its disposition (runbook H4). Today they are covered only by Day 8 unit tests (35/35) | review fix 3, row 7 | failure paths | M | yes |
| 8 | Replay as the hop-10 Fargate task (`accelya-m10-<id>-replay`) with its own task role (`s3:GetObject` archive/*, `sqs:SendMessage` on the main queue only), sorted `(pnr, cancellation_timestamp, event_id)` as the reference requires (mine sorts by arrival), and fingerprinting only the run's `ingest_dt` partitions (mine reads all of `archive/` and `decisions/`, which won't scale) | review row 3; self (Lab 3; REFERENCE_ARCHITECTURE hop 10) | idempotency / ordering | M | yes (needed with #3) |
| 9 | Replay horizon guard: refuse archived events older than the 90-day idempotency TTL and point them at correction mode (`refund_correction` events, H6). Past the TTL, 5b finds nothing and the decider re-decides against today's ticket state (a new R-DUPREFUND record) | self (trace note section 3, "what would not survive") | idempotency | S | yes |
| 10 | Day 9 alarms deployed with the estate and paging, with each threshold's rationale written down: today only the 3 m8 queue alarms are live; my 4 Day 9 alarms (inference error rate, container task failed, decider errors, batch failures) exist only on `day9-shoaib` | review row 8 | observability | S | yes |
| 11 | Decide the 2 cost WATCH lines: set retention on `/aws/sagemaker/Endpoints/accelya-m8-shoaib-refund-risk` (NEVER EXPIRES today), and add lifecycle rules to the m4 bucket (`raw/`, `quarantine/`, `manifests/`: none today); record both in `m9-cost-review.md` | review row 10 | cost | S | yes |
| 12 | Per-ticket traceability on the batch side: carry `correlation_id` (or the source event id) as a column through validated/ and curated/, joined in Athena, instead of per-row log lines. Today hops 1-3 prove the file and the job, not the ticket | self (trace note section 1, "thinnest"); review row 6 | observability | M | no - a fast follow |
| 13 | Keep the AI trail: commit the Day 10 prompts and the assistant's key outputs (plan, rejected story, the `$LG` failure and fix) under `day10/prompts/`, as earlier modules did | review row 12 | AI use | S | no |
| 14 | Capstone scripts and tests run in CI on Linux, not on a laptop: on Git Bash `$LG` arrived as `C:/Program Files/Git/aws/...` and broke the first outcome wait (fixed: name derived from `$L`); `day4/tests` fails 1/23 on Windows only (S3 key built with `\`). CI removes the class of bug | self (Lab 1 failure); review row 1 | delivery | S | no |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account with guardrails:** separate dev, staging and prod accounts under AWS Organizations, with SCPs for region lock (us-east-1), no public S3 and no IAM users. Prod data (PNRs, fares) never reaches a dev account; the replay and correction jobs run only in prod, under their own roles (backlog #3, #4, #8).
2. **CI/CD instead of laptop deploys:** every merge runs the golden tests (decide 24/24, risk 23/23, decider 35/35), determinism 3/3 and the capstone flow against staging (reconcile all OK, over-refund 0 rows, replay UNCHANGED). Then `sam deploy` to prod through a pipeline with a HITL approval (H5), and a decision-diff dry-run for any rule, threshold or model change.
3. **SLOs that page:** e.g. 99 % of cancellations decided within 60 s of the API's 200; 0 messages in any DLQ; open reviews older than 24 h = 0. Each has an alarm with a runbook line and a named on-call owner, and settlement figures are reconciled daily by event ID, not by count.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass):

The Day 10 capstone prompt: "refer to `day10/` and understand what is to be done for the capstone; do a detailed
analysis and give me the best possible implementation". On its own it is vague. It worked because of what the
assistant was made to read before writing anything:
- **Context:** LABS.md, the reference architecture, and the real Day 4 validator, Day 5 enrich job and Day 8
  decider (handler, store, archive, API mapping), not summaries of them. That is how it found the facts that
  decide whether a replay works: the API dedups on `event_id`, 5b keys on the payload hash, and Firehose buffers 60 s.
- **Constraints:** AGENTS.md (airline vocabulary, Decimal money, no amounts or PII in output, `accelya-m<n>-<id>-`
  names, the six service-boundary questions per new hop).
- **An expected output:** the plan computes every story's decision with the decider's own `decide()` before
  anything is sent, so "6/6 as expected" was checkable.
- **Tests to pass:** reconcile all OK, over-refund 0 rows, replay UNCHANGED, determinism 3/3.

What made it better than my earlier prompts was demanding a check I could run, not a description. Its weak spot
confirms it: the one part with no offline test (the CloudWatch outcome wait) is the one that failed on the first
live run.
