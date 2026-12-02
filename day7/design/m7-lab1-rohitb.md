# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `rohitb`  ·  Assistant used: `Claude Code`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | 5: the FIFO message group stays locked until the Lambda returns; 02 is not delivered while 01 is in flight or being retried. | 2: `StartExecution` (Standard) returns as soon as the execution starts, the message is deleted and 02 is delivered while 01's workflow still runs. Order holds only with a synchronous Express execution (`StartSyncExecution`, max 5 min) or a per-ticket lock. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | 5: the record raises, `SqsFifoPartialProcessor(skip_group_on_error=True)` returns it and the rest of its PNR; after maxReceiveCount 5 it goes to the DLQ. Other PNRs carry on. | 3: the step's Retry/Catch handles it inside the execution; the SQS message is already gone, so the DLQ, the redrive and the queue alarm don't see it. Needs a second failure path (failed-execution alarm, re-drive from the execution history). |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | 4: one Lambda request per batch (up to 10 records), about 5,000-50,000 requests/day; DynamoDB and Firehose costs are the same in both. | 2: about 8 state transitions per event (5a-5h) = 400,000/day; on Standard workflows that is billed per transition (us-east-1 list price $0.025 per 1,000), about $10/day before the Lambda steps. Express is cheaper but billed by duration and loses the long history. |
| 4 | One event's logs: one place, one correlation_id? | 5: one log group, every line has correlation_id, message_id, attempt; the dead-letter trail is one Logs Insights query. | 3: logs split across the queue Lambda, the execution history and each step's log group; correlation_id has to be passed in the execution input and re-logged by every step. |
| 5 | Local tests without AWS | 5: plain functions + fakes; `run_tests.py` runs 42 tests in under a second. | 2: needs Step Functions Local or mocked ASL, plus a test per step Lambda; the state machine definition itself is hard to unit test. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | 3: the Lambda timeout and the queue visibility timeout grow (6x the function timeout); a slow model holds the PNR group, which is the intended ordering cost. | 4: a Task state with its own TimeoutSeconds and Retry, no Lambda timeout pressure; the clearest win for B. |

**Choice:** `A. Direct Consumer`

**The one fact that decided it:** per-PNR order. With the FIFO queue the Direct Consumer keeps 02 waiting behind 01 for free; the Orchestrator deletes the message once the execution starts, so ordering and the DLQ would have to be rebuilt inside Step Functions.

**What the assistant got wrong or left out (at least one):** the orchestrator sketch assumed "the queue keeps order", but an asynchronous `StartExecution` ends the queue's job immediately: the ordering guarantee stops at the Lambda that starts the workflow.

**When I would choose the other one:** when one refund decision becomes a long-running process with human or external waits (a reviewer approval in §5a, a payment callback): a Standard workflow can wait up to a year with a task token, which a Lambda on a queue cannot.
