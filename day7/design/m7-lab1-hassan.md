# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `hassan`  ·  Assistant used: `Claude Code (Opus 5.5)`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0
Variants: `day7/design/m7-lab1-variants-hassan.md`

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**: the FIFO group is held until the Lambda returns; `SqsFifoPartialProcessor(skip_group_on_error=True)` keeps a failed PNR's later records back | **2**: async `StartExecution` returns at once, so 02 can start before 01 finishes. Only `StartSyncExecution` keeps order, and it works only with **Express** workflows |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5**: the exception returns the record and the rest of its PNR to SQS; after 5 receives they move to the DLQ together, in order; the `event.retrying` / `event.dead_lettering` lines form the trail | **2**: async: the message is already deleted, so retries live in the workflow and the DLQ and Day 6 trail never see the failure. Sync: the Lambda must check `status == SUCCEEDED` and raise, which rebuilds A's behaviour with extra code |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5**: Lambda requests ($0.20/M) + 512 MB × ~0.2 s duration ≈ $3 a month for 1.5 M events | **2**: Standard: ~8 transitions × 1.5 M = 12 M × $25/M ≈ $300 a month. Express sync (the only order-safe form) ≈ $1/M requests + duration ≈ $2, but ~5 extra Lambda invokes per event plus the queue Lambda billed while it waits ≈ $10-15 a month |
| 4 | One event's logs: one place, one correlation_id? | **5**: one log group, filter on `correlation_id` | **2**: queue Lambda + each step Lambda + workflow logs; `correlation_id` must be threaded through every state's input. Express keeps no console execution history, only what is sent to CloudWatch Logs |
| 5 | Local tests without AWS | **5**: `decide()` is pure and the handler takes fakes: `day7/tests` runs with no AWS | **3**: step Lambdas test the same way, but the workflow (Choice, Catch, Retry, the commit-conflict loop) needs the TestState API (an AWS call) or mocked services |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4**: one call inside 5e (reference doc: 1 s connect + 2 s read, no retry, `R-NOMODEL` on failure); it has to fit the 30 s function timeout and the time-budget paths | **3**: one more Task state with `TimeoutSeconds` + Catch → `R-NOMODEL`; the retry/timeout config is declarative and visible. But the queue Lambda's timeout must cover the whole sync workflow, and Standard adds a paid transition |
|   | **Total** | **29 / 30** | **14 / 30** |

**Choice:** `A`

**The one fact that decided it:** per-PNR order. The FIFO group only waits while the consumer is working, so B keeps order only with
`StartSyncExecution`, which requires Express. At that point B is A with a workflow engine wrapped around the same five
calls: more functions, more log groups, and failures that SQS no longer owns, for a ~200 ms decision.

**What the assistant got wrong or left out (at least one):**
- The slide's $300 a month uses **Standard** pricing ($25 per million transitions), but order needs **Express**
  (`StartSyncExecution` supports Express only), which costs a few dollars a month. B loses on order, failure ownership
  and logs, not mainly on cost.
- **PII in workflow logs:** Step Functions passes the whole event between states. Standard execution history and Express
  logging with `includeExecutionData: true` store state input/output, including `fare_amount`, `passenger_name` and
  `contact_email`. That breaks the logging contract unless `includeExecutionData` is false. Neither variant mentioned it at first.
- **Lambda budget:** B needs the queue Lambda plus 3-4 step Lambdas, against the course limit of 10 functions in total.
- **Timeout mismatch:** the template says a 5 s model timeout; the reference doc (hop 5, step 5e) says 1 s connect + 2 s read.
  I scored against the reference doc.

**When I would choose the other one:** when the flow has to **wait**: a human approval that takes days (reference doc §5a HITL,
`refund_correction`), a payment callback, or many branching steps with their own retries. That calls for a **Standard**
workflow (Express runs for at most 5 minutes), started after the decision is committed, so it never sits in the FIFO path.

---
AWS claims checked (verify against the docs before you submit):
- `StartSyncExecution` is for Express workflows only: https://docs.aws.amazon.com/step-functions/latest/apireference/API_StartSyncExecution.html
- Express max duration 5 min, no console execution history: https://docs.aws.amazon.com/step-functions/latest/dg/choosing-workflow-type.html
- Pricing (Standard $0.025 per 1,000 transitions; Express per request + GB-s): https://aws.amazon.com/step-functions/pricing/
- `includeExecutionData`: https://docs.aws.amazon.com/step-functions/latest/dg/cw-logs.html
- FIFO + Lambda ordering, partial batch response: https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-errorhandling.html
