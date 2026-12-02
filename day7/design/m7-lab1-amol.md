# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `amol`  ·  Assistant used: `Claude Code (Opus 5.5)`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

## The two variants

### A. Direct Consumer (one Lambda, steps called in order)

```python
processor = SqsFifoPartialProcessor(skip_group_on_error=True)       # a failed record holds back its PNR group
processor.raise_on_entire_batch_failure = False

@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    try:
        archive.archive_batch(firehose, CFG.archive_stream, raw_lines(event["Records"]))   # 5a: every raw record first
    except ArchiveError:
        log_error("batch.archive_failed"); raise                     # nothing decided: whole batch comes back
    return process_partial_response(event, record_handler, processor, context)

def record_handler(record):
    cid = correlation_id_from_attributes(record)                     # never from the body
    attempt = int(record["attributes"]["ApproximateReceiveCount"])
    try:
        event, err = contract.validate(record["body"], VALIDATE)     # 5c
        if err:
            return reject_or_quarantine(err, record)                 # R-INVALID, no retry
        contract.check_version(event, CFG.accepted_versions)
        seen = store.get_idempotency(event["event_id"])              # 5b
        if seen:
            return conflict_or_skip_or_reemit(seen, event)
        booking = REF.booking(event["ticket_number"])                # 5d: BookingNotFound is retryable
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)               # 5e: pure
        store.commit(event, d, ticket["version"])                    # 5f: TransactWriteItems, version check
        emitter.emit(record_for(event, d))                           # 5g: Firehose decisions + SNS
        store.mark_emitted(event["event_id"])                        # 5h
        log_info("refund.decided", decision=d.decision, refund_rule_id=d.refund_rule_id)
    except Exception as exc:
        last = attempt == CFG.max_receive
        log_error("event.dead_lettering" if last else "event.retrying", error_type=type(exc).__name__)
        raise                                                        # record + rest of its PNR go back to SQS
```

Resources: SQS FIFO queue + DLQ (maxReceiveCount 5), event source mapping (batch 10), 1 Lambda + role, DynamoDB
`refund-idempotency` and `ticket-state`, Firehose `refund-archive` and `refund-decisions`, SNS topic, S3 bucket
(quarantine/, archive/, decisions/), CloudWatch alarm on the DLQ.

### B. Orchestrator (queue Lambda starts one Step Functions execution per event)

```python
# 1. Starter Lambda on the FIFO queue
def handler(event, context):
    archive.archive_batch(firehose, CFG.archive_stream, raw_lines(event["Records"]))       # 5a
    for record in event["Records"]:
        sfn.start_execution(stateMachineArn=CFG.state_machine,
                            name=record["messageId"],                # one execution per message
                            input=json.dumps({"body": record["body"],
                                              "correlation_id": correlation_id_from_attributes(record),
                                              "message_id": record["messageId"]}))
    return {"batchItemFailures": []}                                 # SQS deletes the batch now

# 2. State machine (Amazon States Language, sketched)
StartAt: Validate
Validate:    Task lambda:validate      Catch: invalid  -> Quarantine         Next: Idempotency
Idempotency: Task dynamodb:getItem     Choice: seen    -> SkipOrReemit       Next: LoadState
LoadState:   Task lambda:load_state    Retry: BookingNotFound x5, backoff    Next: Decide
Decide:      Task lambda:decide        (pure)                                Next: Commit
Commit:      Task lambda:commit        Retry: CommitConflict x3              Next: Emit
Emit:        Task lambda:emit          (Firehose + SNS)                      Next: MarkEmitted
MarkEmitted: Task dynamodb:updateItem                                        End: true
Any state:   Catch: States.ALL -> DeadLetter   (own DLQ / alarm: the SQS DLQ never sees it)
# correlation_id travels in the state input and must be copied into every step's log lines
```

Resources: everything in A, plus a Step Functions state machine (Standard) + its IAM role, about 6 step Lambdas + roles,
the state machine's CloudWatch log group, and a separate dead-letter path (queue or table) plus alarm for failed
executions.

## Scores

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**. 02 is only handled after 01's `record_handler()` returns; if 01 raises, `skip_group_on_error=True` returns 02 too (Day 6 Lab 4 proved it: 02 stuck behind the 1.1 event). | **1**. `StartExecution` returns as soon as the execution starts, so the SQS record is deleted while 01 is still running; 02's execution can start and finish first. Order is lost unless each record waits for its execution to finish. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5**. The record raises → `batchItemFailures` → message and the rest of its PNR return to the queue, retried up to 5 times, then the DLQ; other PNRs carry on. One `event.retrying` / `event.dead_lettering` line per attempt is the trail. | **2**. The SQS message was already deleted when the execution started, so the queue's retry and DLQ never see the failure. Retries and the dead-letter path must be rebuilt in Retry/Catch, and later events for the PNR are not held back. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5**. 1.5M events/month in batches of up to 10 → 0.15M–1.5M Lambda requests × $0.20/M = **$0.03–$0.30/month** in requests, 0 state transitions. | **2**. About 8 transitions per event (7 states + start) × $0.000025 = $0.0002/event → **about $300/month** on Standard, plus about 6 step Lambda requests per event (9M × $0.20/M ≈ $1.80). Express is $1.00 per million requests plus duration, but changes the execution guarantees. |
| 4 | One event's logs: one place, one correlation_id? | **5**. One log group (`/aws/lambda/accelya-m7-amol-refund-decider`); every line carries `correlation_id`, `message_id` and `attempt` (handler docstring). | **2**. Lines spread across the starter Lambda, about 6 step Lambdas and the execution history; `correlation_id` must be threaded through every state's input, or it is lost. |
| 5 | Local tests without AWS | **5**. `python day7/tests/run_tests.py` drives the real handler with fakes for `firehose`, `store` and `emitter`: 18 tests, no account. | **2**. Each step Lambda can be unit-tested, but the state machine (the order, Retry, Catch) is not exercised by any local unit test; it needs a deployed workflow. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4**. Step 5e gains `InvokeEndpoint` inside the same Lambda; its timeout counts against the Lambda timeout (30 s, visibility 180 s = 6×), and a timeout falls back to MANUAL_REVIEW `R-NOMODEL`. | **4**. A new Task state with `TimeoutSeconds` and a Catch to the `R-NOMODEL` path is clean to express, but adds about 2 more transitions per event. |

**Choice:** A, Direct Consumer

**The one fact that decided it:** with B, `StartExecution` returns before the work is done, so SQS deletes the record
and per-PNR order (criterion 1) is lost. Strict per-PNR order is a requirement in `docs/REFERENCE_ARCHITECTURE.md` §1,
and §1 also lists "no Step Functions" as a non-goal (§10: "the flow is a single decision step").

**What the assistant got wrong or left out (at least one):**
- The Lab 1 template says the Module 8 model call has a **5 s timeout**, but `docs/REFERENCE_ARCHITECTURE.md` §7
  (Lambda → SageMaker) says **sync, 1 s + 2 s** with no retry. Criterion 6 was scored against the template; check
  which one Module 8 actually uses.
- Prices: Step Functions figures were read from https://aws.amazon.com/step-functions/pricing/ (worked examples:
  $0.000025 per state transition, $1.00 per million Express requests). The Lambda $0.20 per million requests came
  from https://aws.amazon.com/lambda/pricing/, of which only part of the page was read verbatim: **verify it**.
- B's "about 8 transitions" and "about 6 step Lambdas" assume one state per step 5a-5h; a real design could merge
  steps or use direct integrations, which changes both numbers.

**When I would choose the other one:** when one event's processing has many independent steps, long waits or human
approval inside it (e.g. a refund needing a reviewer before payment), where per-event visual history and per-step
Retry/Catch matter more than strict per-PNR order, and the volume makes per-transition cost acceptable.
