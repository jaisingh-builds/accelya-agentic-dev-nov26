# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `akhil`  ·  Assistant used: `Devin`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5** — the record stays in-flight for the whole 5a-5h run; SQS hides the rest of the message group until it is deleted, so 02 cannot start before 01 finishes. Same behaviour Day 6 Lab 1 measured (A2 blocked behind A1). | **2** — `StartExecution` is async: Lambda returns, SQS deletes the message, the group releases, and the workflow for 01 can still be running while 02's workflow starts. Order only survives with `StartSyncExecution` on an Express workflow, which re-couples the queue to the flow anyway. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5** — the exception leaves the record un-deleted; `SqsFifoPartialProcessor` returns it in batchItemFailures and `skip_group_on_error` fails the remainder of the same group, so the PNR stalls as one unit and retries via SQS -> DLQ, exactly the Day 6 trail. | **3** — the SQS message was already deleted at StartExecution, so the queue sees success; retries live inside the state machine's Retry/Catch and the Day 6 DLQ trail is blind to them. A stuck workflow never re-enters the queue's redrive path. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5** — one Lambda invocation per batch (<=10 records): 50k events ≈ 5k+ invocations/day, pennies. | **2** — Standard workflow ≈8 states/event → ~400k transitions/day ≈12M/month ≈ $300 at $25/M (docs.aws.amazon.com step-functions pricing) — for a ~200 ms decision. |
| 4 | One event's logs: one place, one correlation_id? | **5** — every line lands in `/aws/lambda/…-refund-decider` under one correlation_id; the Day 2 contract checker reads it directly. | **3** — Lambda invoke log + separate SFN execution history per event (console or `GetExecutionHistory`); correlation_id must be threaded through the execution input to join the two. |
| 5 | Local tests without AWS | **5** — the suite runs 24 decide cases + 18 decider tests against fakes (FakeFirehose/Store/Emitter) in <1 s; decide() is pure. | **2** — unit tests only cover each task state in isolation; end-to-end needs TestState per state or a mocked SFN client — the orchestration logic itself (Choices, Catch) isn't exercised. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4** — one more function call inside step 5e's neighbour with a timeout parameter; no structural change. | **3** — one more Task state plus timeout/retry config in the ASL definition; a 5 s model call is trivial for SFN but adds definition complexity for zero gain. |

**Choice:** `A`

**The one fact that decided it:**
Row 1 — `StartExecution` releases the SQS record before the work is done, so the FIFO group stops enforcing per-PNR order. The refund decider's correctness rests on ordering (Day 6 Lab 4 showed what breaking it costs); a pattern that voids the guarantee disqualifies itself regardless of its other merits.

**What the assistant got wrong or left out (at least one):**
The sketch underplays the sandbox limit: making each workflow step a Lambda would need ~6 more functions and blow the course cap of 10 — B would be forced onto direct SDK integrations, which can't host `decide()`'s pure-Python logic at all without rewriting it as Choice states. It also omitted that SNS/S3/DynamoDB calls inside a Standard workflow still need IAM permissions per integration — more roles to review.

**When I would choose the other one:**
When the flow genuinely needs long waits or human pauses — e.g., a refund that must wait for an approval or a supplier response over days — where Lambda's 15-minute cap can't span the wait. A sync Express workflow is also reasonable if ordering must be kept but the steps already exist as separate services. For a 200 ms decide() it is pure overhead.
