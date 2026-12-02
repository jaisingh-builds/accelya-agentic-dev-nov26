# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `snehal`  ·  Assistant used: `Devin`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

B is scored as typically built (Step Functions Standard, `StartExecution`); the sync Express alternative is noted.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**: the FIFO group is held until the Lambda returns; `skip_group_on_error=True` returns the failed record and the rest of its PNR | **1**: `StartExecution` returns at once, SQS deletes the message, so 02 can overtake 01 (sync Express `StartSyncExecution`: 4) |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5**: the record and its PNR return to SQS, reach the DLQ after `maxReceiveCount`, the alarm fires, and the `event.retrying` / `event.dead_lettering` lines are the trail | **2**: retries move into the workflow and the execution ends `FAILED`; the SQS DLQ and its alarm never see it, and the PNR is not held |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5**: about 1 Lambda invocation per batch of up to 10; a few dollars a month in total | **1**: about 8 transitions x 1.5M executions a month = 12M x $25/M, about $300/month on Standard, plus about 3 extra Lambda invocations per event (sync Express: about $3/month, score 4) |
| 4 | One event's logs: one place, one correlation_id? | **5**: one log group, one `correlation_id` on every line, with `message_id` and `attempt` | **3**: Lambda logs plus execution history (Standard) or Express execution logs (only if logging is enabled), joined by execution name or correlation id |
| 5 | Local tests without AWS | **5**: unit tests with fakes, `run_tests.py` in about 0.1 s | **2**: each step can be unit-tested, but the Retry, Catch and Choice wiring needs the TestState API (calls AWS) or mocks |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4**: one call inside 5e, only for an APPROVE, with a 1 s connect + 2 s read timeout and an `R-NOMODEL` fallback; the Lambda and visibility timeouts must grow to fit (30 s / 180 s in the reference) | **4**: one more Task state with `TimeoutSeconds` and a Catch to `R-NOMODEL`; declarative, but with sync Express it still has to fit in the queue Lambda's timeout |
| | **Total** | **29 / 30** | **13 / 30** (about 22 with sync Express) |

**Choice:** A, Direct Consumer.

**The one fact that decided it:** per-PNR order. A fire-and-forget `StartExecution` lets SQS delete the message
before the decision is made, so two events for the same ticket can race, and the ticket state machine (§5) depends on
processing them in order.

**What the assistant got wrong or left out (at least one):**
- The cost argument is weaker than it looks: the $300/month is for Standard. Sync Express costs about $3/month, and it
  is the only B variant that keeps order. The real gap is ordering, retry ownership and complexity, not price.
- Sync Express is at-most-once: an interrupted call is not retried by Step Functions, so safety would depend on SQS
  retries plus the 5b idempotency check.
- Sandbox limit: `AGENTS.md` allows at most 10 Lambda functions for the course, and B needs 3 or more for this hop alone.
- SQS cannot start a state machine by itself: B needs a Lambda or EventBridge Pipes, an extra hop that §10 argues against.

**When I would choose the other one:** long flows with waits, such as MANUAL_REVIEW -> human approval ->
`refund_correction`, which can take days. Step Functions Standard with `.waitForTaskToken` fits that, not a
sub-second refund decision.
