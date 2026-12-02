# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `darshan`  ·  Assistant used: `Devin`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5** - FIFO `MessageGroupId = pnr` holds 02 while 01 is in flight; `SqsFifoPartialProcessor(skip_group_on_error=True)` returns 01 **and** the rest of its PNR on a failure. Proven by `test_a_poison_record_holds_back_its_own_pnr_only`. | **2** - order holds only if the queue Lambda blocks on `StartSyncExecution`, which exists for **Express only**. An async start (Standard) deletes the message at once, so 01 and 02 of one PNR run concurrently. Sync Express is **at-most-once** (AWS docs, "Standard vs. Express Workflows"), so SQS must supply the retry. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5** - `CommitConflict` re-reads from 5b up to 3 times, then raises: ERROR `event.retrying`, the record and the rest of its PNR go back to the queue, and after 5 receives they move to the DLQ together and in order. Nothing was emitted, so a retry is safe (`test_three_commit_conflicts_raise`). | **3** - the Commit `Catch` can loop to Idempotency, but "at most 3" needs an extra counter state. A FAILED sync execution makes the starter raise, giving the same SQS/DLQ path. With Standard async there is no SQS path: you build your own Catch → DLQ, and order is already gone. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5** - about 0.1 Lambda invocations per event (batch 10), plus the same DynamoDB, Firehose and SNS calls both variants need. | **2** - everything in A, plus ~5 step-Lambda invocations per event (instead of 0.1), plus either Express (1 request, $1.00/M, plus duration) or Standard (~10 transitions × 50,000 = 500k/day × $0.025/1,000 ≈ **$12.50/day** in transitions alone; AWS pricing page). |
| 4 | One event's logs: one place, one correlation_id? | **5** - one log group; every line carries the same `correlation_id`, `message_id`, `attempt` and `code_version`; the Lab 4 trail is one Logs Insights query. | **2** - spread over the starter's, ~5 step Lambdas' and the state machine's log groups; `cid` must be threaded through every input. Execution logging with `includeExecutionData` would put fares and names in the logs, so it has to stay off. |
| 5 | Local tests without AWS | **5** - 42 tests (24 golden `decide` cases + 18 handler tests) run locally with fakes, no AWS account. | **2** - each step Lambda is testable locally, but the workflow (Choice, Catch, the commit loop) isn't: Step Functions Local is **unsupported** (AWS docs); the TestState API is the alternative but runs against an AWS account. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4** - one `invoke_endpoint` inside 5e (APPROVE only), 1 s connect + 2 s read, no retry, fallback `R-NOMODEL`; the deadline paths (score / `deadline` / `out_of_time`) are hand-written from `get_remaining_time_in_millis`. | **4** - a Task state with `TimeoutSeconds` and a Catch → `R-NOMODEL` makes the timeout declarative and visible; but it adds a Choice + Task (~3 transitions), splits `decide()` into "rules" and "after score", and the starter Lambda still waits for the whole workflow inside its 30 s. |

**Totals:** A 29/30 · B 15/30

**Choice:** `A` (Direct Consumer)

**The one fact that decided it:** B keeps per-PNR order only if the queue Lambda waits on `StartSyncExecution`, which is
Express-only and **at-most-once**. Order is the first requirement of hop 2, and A gets it from the FIFO queue alone
with no extra moving part.

**What the assistant got wrong or left out (at least one):**
- It wrote the commit retry as `Catch` on `DynamoDB.TransactionCanceledException` without checking the exact error name the
  `aws-sdk:dynamodb:transactWriteItems` integration raises. Unverified: check it before anyone builds B.
- It gave B's Standard cost in transitions but no dollar figure for A, so the cost row compares one number with a shape.
- It didn't mention that Express workflows cap at 5 minutes, or that Express keeps no execution history unless logging
  is turned on, so a failed B run is invisible without the extra log group.
- Checked and **correct**: sync Express = at-most-once, Step Functions Local unsupported (use TestState), Standard
  $25 per million transitions, Express $1.00 per million requests plus duration.

**When I would choose the other one:** when a step has to **wait**, e.g. H1 refund review, where a human answers hours
later. A Standard workflow with `.waitForTaskToken` holds the state for up to a year with exactly-once execution and a
visual history per refund, which a 30 s Lambda can't. The same goes for many independent services, each needing its own
retry policy. Per-PNR order would then come from the state machine, not the queue.
