# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `shrivatsa`  ·  Assistant used: Claude Code (Sonnet 5.5)  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

> DRAFT: the choice (A) is mine. The scores and facts below were drafted by the assistant from its own two sketches
> and `docs/REFERENCE_ARCHITECTURE.md`; edit them before relying on them. Nothing here was run in AWS.

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**. FIFO group = pnr, and `skip_group_on_error=True` returns a failed record and the rest of its PNR, so 02 is not processed until 01 is deleted. | **2**. With an async `StartExecution` the starter returns and the message is deleted before the workflow finishes, so 02's workflow can finish before 01's. Order holds only if the starter waits (sync Express) or order is rebuilt another way. |
| 2 | A failure in step 4 (commit, 5f): what happens to the message and to the rest of the PNR? | **5**. The `TransactWriteItems` is all or nothing, nothing is emitted yet, so the record is returned in `batchItemFailures`, retried, and after `maxReceiveCount` 5 goes to the DLQ with the rest of its PNR. Other PNRs carry on. | **2**. The step's own Retry/Catch handles it, but SQS no longer holds the message, so the DLQ is not used by itself. The DLQ path has to be built by hand (a Catch that sends to the DLQ), and the rest of the PNR may already be running. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **4**. SQS requests, one Lambda invocation per batch (up to 10 records), a few DynamoDB operations, Firehose records. No orchestration charge. | **3**. Everything in A plus a charge per state transition (about 9 states x 50,000 = 450,000 a day). The per-transition price is **not verified** here. Express would be priced per request and duration (also not verified). |
| 4 | One event's logs: one place, one correlation_id? | **5**. One log group; the correlation_id is set per record from the SQS message attribute and is on every line. | **2**. The starter, each step Lambda and the execution history are separate places; the correlation_id has to be threaded through every state's input. |
| 5 | Local tests without AWS | **5**. Plain Python with fakes: `day7/tests/test_handler.py` already runs the handler with a fake Firehose, store and emitter. | **3**. Each step Lambda tests as plain Python, but the workflow wiring needs the Step Functions TestState API or Step Functions Local (not checked). |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **3**. One more call inside the decide step. 5 s fits the 30 s function timeout; on failure the decision is `R-NOMODEL`. Handler gets slower, the shape does not change. | **4**. The model call is its own state with its own timeout, Retry and a Catch to `R-NOMODEL`. |

**Choice:** A

**The one fact that decided it:** per-PNR order and "a failing message and the later messages of the same PNR move to the
DLQ together and in order" (`docs/REFERENCE_ARCHITECTURE.md` hop 3) come from FIFO plus `skip_group_on_error` with no
extra code. B would have to rebuild both, and for refunds a later cancellation applied before an earlier one gives a
wrong decision.

**What the assistant got wrong or left out (at least one):**
- The Step Functions per-transition price, the Express limits (a 5-minute sync limit) and the Step Functions Local /
  TestState claims were written from memory and **not checked against the AWS docs**, so criteria 3 and 5 for B are unverified.
- It said "step 4" without defining it. It meant commit (5f), but the prompt's list, the 5a-5h letters and the hop
  numbers each give a different step.
- It gave no cost figure for A, only a list of request types, so the cost comparison is not quantified.

**When I would choose the other one:** if a step could run longer than a Lambda timeout, or needed a human or external
callback to wait on (for example a slow model call with its own retries in Module 8), or if the flow grew several
branches where an execution history is worth the extra cost. Even then I would need a way to keep per-PNR order. The
reference architecture lists Step Functions as a non-goal for the current single-step flow.
