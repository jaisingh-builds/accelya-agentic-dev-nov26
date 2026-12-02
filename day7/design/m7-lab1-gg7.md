# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `gg7`  ·  Assistant used: `Claude Code`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

> DRAFT scored by the assistant at the learner's request. Prices below are list prices from memory (us-east-1),
> NOT yet checked against aws.amazon.com/pricing. Verify before committing.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**. The record stays in flight until the handler returns, so FIFO holds 02 behind 01 with nothing extra to build; `skip_group_on_error=True` keeps a failure inside its PNR. | **3**. Order holds only if the starter waits with `StartSyncExecution` (Express only). An async start deletes the message when the execution starts, so 01 and 02 can run at the same time. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5**. `CommitConflict` loops back to the idempotency step (max 3), anything else logs `event.retrying` and raises: the record and the rest of its PNR go back, DLQ after 5 receives. Nothing committed or emitted, so a retry is safe. | **4**. `Catch` on the commit Task loops to Idempotency, other errors fail the execution; the starter turns `status != SUCCEEDED` into a raise, then the same SQS retry/DLQ path. Visible in the diagram, but every SQS retry restarts the whole workflow. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5**. Worst case 1 record per invocation: 50,000 Lambda requests/day (1.5 M/month, about $0.30) + about 5,000 GB-s/day at 512 MB × 0.2 s (about $2.50/month). No transitions. | **3**. Lambda requests about ×5 (starter + 4 steps: 250,000/day, 7.5 M/month, about $1.50) + 1.5 M Express requests/month (about $1.50) + Express duration + the starter billed while it waits. Standard instead would be about 10 transitions × 50,000 = 15 M/month, about $375/month. DynamoDB, Firehose and SNS are the same in both. |
| 4 | One event's logs: one place, one correlation_id? | **5**. One log group; every line carries `correlation_id`, `event_id`, `message_id`, `attempt`, so one Logs Insights filter shows every attempt. | **2**. Starter + one log group per step Lambda + the execution log group. Express has no console history, and `includeExecutionData` must stay `false` or the payload (fare, name, email) is logged. One trail needs a multi-group query. |
| 5 | Local tests without AWS | **5**. `run_tests.py` with the existing fakes; `decide()` is pure (24 golden cases). | **2**. Step Lambdas test the same way, but the routing between states needs Step Functions Local (Docker) or the `TestState` API (AWS). |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **3**. A client call with a 5 s timeout inside the Lambda, `R-NOMODEL` on failure, `model_version` in the pins; the Lambda is billed while it waits and the fallback is only visible in code and logs. | **4**. A `RiskScore` Task (`sagemakerruntime:invokeEndpoint`, `TimeoutSeconds: 5`) with a `Catch` to `R-NOMODEL`: timeout and fallback are visible states. The sync starter still waits for the whole execution. |
|   | **Total** | **28 / 30** | **18 / 30** |

**Choice:** `A`

**The one fact that decided it:** B keeps per-PNR order only if the starter Lambda waits synchronously for every
execution, so it pays for the orchestration *and* still has a Lambda waiting, for a flow that is a single decision step
(`docs/REFERENCE_ARCHITECTURE.md` §10).

**What the assistant got wrong or left out (at least one):**
- The sketch gave per-event counts only, no figure at 50,000 a day (worked out above, prices still to verify).
- It left out a timeout risk in B: the FIFO processor runs records one by one, so a batch of 10 sync executions must
  finish inside the starter's 30 s Lambda timeout; with a 5 s model call in each, 10 × 5 s already exceeds it. B would
  need batch size 1 or a longer timeout (and a visibility timeout ≥ 6× that).
- It did not tie B's extra Lambdas to the sandbox limit: 4-5 more against the course's 10 (2 in use).
- Claims to check in the docs: `StartSyncExecution` is Express-only with a 5-minute limit; Express has no console
  execution history; `sagemakerruntime:invokeEndpoint` is available as an SDK integration.

**When I would choose the other one:** when the decision stops being one step: several model calls or branches that run
in parallel, a long wait for a human reviewer (Standard workflow with a task token, hours or days), or an auditor who
needs a visual per-event execution history. Per-PNR order would then have to come from the ticket-state version check
and `cancellation_timestamp`, not from the queue.
