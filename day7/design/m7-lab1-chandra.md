# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `chandra`  ·  Assistant used: `Devin`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.
Both variants are in the appendix below. Volume assumption for row 3: 50,000 events/day = 1.5 M/month.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5** - yes. The record is deleted only when the handler returns, and `SqsFifoPartialProcessor(skip_group_on_error=True)` returns the failed record and the rest of its group. 02 is never delivered while 01 is in flight or failing (seen live in Day 6 Lab 4: `RS52AB 01 -> 03` only after 02 left). | **1** - no, with async `StartExecution`. The Lambda returns once the execution *starts*, SQS deletes 01, the group unlocks, and 02's execution runs alongside 01's. Order only holds with `StartSyncExecution` (Express only, max 5 min), where the Lambda waits and pays for the whole workflow. At that point it is a Direct Consumer with an extra hop. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5** - the exception re-raises, and the record plus later records of the same PNR go back to the queue. It is retried up to `maxReceiveCount`, then goes to the DLQ (and the DLQ alarm fires). `event.retrying` / `event.dead_lettering` lines rebuild the trail from logs alone (Lab 4). | **2** - the message is already gone (deleted on `StartExecution`). The failure lives in the execution: you need `Retry`/`Catch` in the state machine, a second dead-letter path (failed executions, redrive for Standard), and a second alarm. Later events of the PNR have *already run*, so a fix and redrive can apply 01 after 02. That is the stale-state problem by design. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5** - one Lambda invocation per batch of up to 10 records: about 150k-1.5M requests/month, about $0.03-0.30 at $0.20/M. Duration is roughly 1.5M × 0.2 s × 0.25 GB = 75k GB-s, about $1.25. No orchestration charge. | **2** - **Standard**: about 10 transitions/event (start, 7 tasks, choices) × 1.5M = 15M × $0.000025 = **about $375/month**, plus about 7 Lambda calls/event (10.5M requests). **Express**: $1.00/M requests ($1.50), plus duration at 64 MB × about 1 s, roughly 26 GB-hours × $0.06 (about $1.56), plus the same per-step Lambdas. Cheap only as Express, and Express gives up exactly-once execution and Standard's redrive. |
| 4 | One event's logs: one place, one correlation_id? | **5** - one log group `/aws/lambda/accelya-m7-chandra-refund-decider`. `correlation_id` comes from the message attribute and goes on every line with `event_id` and `attempt`. One Logs Insights query rebuilds a story. | **2** - logs are split across the starter Lambda, about 7 step Lambdas (7 log groups) and the execution history. `correlation_id` has to be passed through the state input to every task by hand, and Express keeps no execution history unless CloudWatch logging is turned on (billed). |
| 5 | Local tests without AWS | **5** - plain `unittest` with fakes for Firehose, Store and Emitter (`day7/tests/fakes.py`). 24 decide + 18 handler tests run offline in seconds. | **2** - the step Lambdas can be unit-tested, but not the workflow. AWS docs: *"Step Functions Local does not provide feature parity and is unsupported"*. The recommended `TestState` API runs in an AWS account (`states:TestState`, mocks optional), so it is not offline. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **4** - one more call in step 5e with a 5 s client timeout. On timeout: `MANUAL_REVIEW R-NOMODEL`. Budget: a batch of 10 sequential records can add 50 s, so the Lambda timeout and queue visibility timeout (6× the Lambda timeout) must grow. The stored decision is replayed, never recomputed, so a retry can't flip the outcome. | **4** - this is where B looks best: a Task state with `TimeoutSeconds: 5` and a `Catch` to an `R-NOMODEL` branch is clear and visible in the graph, with a native SageMaker integration. But it adds a state transition per event, and with async starts the ordering problem from row 1 is still there. |

**Totals:** A = 29/30 · B = 13/30

**Choice:** `A - Direct Consumer`

**The one fact that decided it:** Per-PNR order comes from SQS FIFO, and FIFO only holds a group while the message is in flight. With an async Orchestrator the Lambda returns on `StartExecution`, SQS deletes the message, and event 02 for the same PNR starts while 01 is still deciding. Keeping order means `StartSyncExecution` (Express only), so the Lambda waits and pays for the workflow anyway. REFERENCE_ARCHITECTURE section 10 also lists Step Functions as a non-goal: "the flow is a single decision step."

**What the assistant got wrong or left out (at least one):**
- **Left out a cost line in both variants:** CloudWatch Logs ingestion. At 1.5M events × about 6 lines × about 400 B, that is roughly 3.6 GB/month at $0.50/GB, about $1.80. For A it is the **largest** line item, larger than Lambda requests. For B it is several times that across 7+ log groups. The comparison is still valid, but the per-event cost claim was incomplete until this was added.
- **Testing claim needed a doc check:** the first assumption for local workflow tests was Step Functions Local. The AWS docs now mark it **unsupported, no feature parity** (no optimized integrations, no distributed map). The scores use the `TestState` API, which needs an AWS account.
- **Pricing checked against the AWS Step Functions pricing page** (us-east-1): Standard $0.000025/transition (4,000 free/month, retries count as transitions); Express $1.00/M requests + $0.06/GB-hour (first 1,000 GB-hours), billed in 64 MB / 100 ms units.

**When I would choose the other one:** when the work for one event becomes a **long-running, multi-step business process with human waits or several independent calls**. Examples: a refund that needs an approval callback (`.waitForTaskToken`), payment-gateway steps with their own retries and compensation, or parallel risk, fraud and fare checks. Ordering would then come from an idempotent state store and `cancellation_timestamp` checks rather than from the queue. A Standard workflow's visual history and per-step redrive are worth $0.000025/transition there, and per-event volume is lower than the cancellation stream.

---

## Appendix - the two variants (assistant output, Part 0)

### A. Direct Consumer - one Lambda on the FIFO queue

```python
# ESM: refund-events.fifo -> refund-decider, batch 10, ReportBatchItemFailures, MaximumConcurrency 5
PROC = SqsFifoPartialProcessor(skip_group_on_error=True); PROC.raise_on_entire_batch_failure = False

@logger.inject_lambda_context(clear_state=True)
def handler(event, ctx):
    archive.archive_batch(firehose, ARCHIVE, [line(r) for r in event["Records"]])   # 5a - all raw records first
    return process_partial_response(event, record_handler, PROC, ctx)

def record_handler(rec):
    cid, attempt = correlation_id(rec), int(rec["attributes"]["ApproximateReceiveCount"])
    try:
        ev, err = contract.validate(rec["body"], VALIDATE)                           # 5c
        if err: return quarantine_and_reject(ev, err)                               # data problem: no raise
        contract.check_version(ev, CFG.accepted_versions)                           # deployment problem: raise
        for _ in range(3):
            sha = canonical_sha256(ev)
            seen = store.get_idempotency(ev["event_id"])                            # 5b
            if seen: return handle_seen(seen, sha)                                  # conflict / skip / re-emit stored
            booking = REF.booking(ev["ticket_number"])                              # 5d (raises BookingNotFound)
            ticket = store.get_ticket(ev["ticket_number"])
            d = decide.decide(ev, ticket, booking, REF)                             # 5e pure function, uses
            record = decision_record(ev, d, cid)                                    #    cancellation_timestamp
            try:
                store.commit(ev["event_id"], sha, record, ticket, d)                # 5f TransactWriteItems
                break
            except CommitConflict: continue                                         #    back to 5b, max 3
        else: raise CommitConflict()
        emitter.emit(record); store.mark_emitted(ev["event_id"])                    # 5g, 5h
        logger.info("refund.decided", extra={...})
    except Exception as e:
        logger.error("event.dead_lettering" if attempt >= CFG.max_receive else "event.retrying",
                     extra={"error_type": type(e).__name__, "error_code": code_of(e)})
        raise                                                                       # record + rest of PNR retried
```

Resources: API Gateway -> SQS FIFO (+ FIFO DLQ, maxReceiveCount 5), 1 Lambda + ESM, 2 DynamoDB tables
(`refund-idempotency`, `ticket-state`), 2 Firehose streams (archive, decisions), S3 bucket, SNS topic(s), DLQ alarm.

- **Order:** FIFO group held while in flight; partial batch skips the rest of the group on error.
- **Step-4 failure:** raise -> retry -> DLQ; trail = `event.retrying`/`event.dead_lettering` lines.
- **Cost:** 1 invocation per batch; no orchestration charge.
- **Logs:** one log group, one cid per record.
- **Local tests:** fakes + unittest, offline.
- **Module 8:** one more call in 5e, 5 s timeout -> `R-NOMODEL`; raise Lambda + visibility timeouts.

### B. Orchestrator - the queue Lambda starts one Step Functions execution per event

```python
# ESM: refund-events.fifo -> starter Lambda
def starter(event, ctx):
    archive.archive_batch(firehose, ARCHIVE, [line(r) for r in event["Records"]])   # 5a stays here
    for rec in event["Records"]:
        sfn.start_execution(stateMachineArn=SM, name=f"{event_id(rec)}-{rec['messageId'][:8]}",
                            input=json.dumps({"body": rec["body"], "cid": correlation_id(rec)}))
    # returns -> SQS deletes every record -> the PNR's next event is released immediately
    # (keeping order needs start_sync_execution: Express only, the Lambda waits up to 5 min)
```

```text
StateMachine RefundDecision (Standard or Express)
  Validate      Task: Lambda validate        Catch(InvalidEvent)  -> Quarantine -> EmitReject -> Succeed
  Version       Task: Lambda check_version   Catch(Unsupported)   -> Fail (execution failed, NOT the SQS DLQ)
  Idempotency   Task: DynamoDB GetItem (direct integration)
  Seen?         Choice: conflict -> EmitReview | duplicate -> Succeed | not emitted -> EmitStored
  LoadTicket    Task: DynamoDB GetItem (direct)  +  Lambda booking lookup  Retry(3)
  Decide        Task: Lambda decide          Retry(2)
  Commit        Task: DynamoDB TransactWriteItems (via SDK integration)  Catch(ConditionalCheckFailed) -> Idempotency
  Emit          Task: Lambda emit (Firehose + SNS)
  MarkEmitted   Task: DynamoDB UpdateItem (direct)
  # Module 8: Score  Task: SageMaker InvokeEndpoint  TimeoutSeconds 5  Catch(States.Timeout) -> NoModel (R-NOMODEL)
```

Resources: everything in A, **plus** a state machine and its execution role, about 5-7 step Lambdas (or SDK
integrations), a CloudWatch log group for Express execution logs, an alarm on `ExecutionsFailed`, and a
redrive/replay process for failed executions (separate from the SQS DLQ).

- **Order:** lost with async start (message deleted at `StartExecution`); kept only with `StartSyncExecution`
  (Express, the Lambda waits and pays for the run).
- **Step-4 failure:** state-machine `Retry`/`Catch`; final failure is a failed execution, not an SQS DLQ message;
  later events of the PNR have already run.
- **Cost:** Standard about 10 transitions/event × $0.000025; Express $1/M requests + GB-seconds; plus per-step Lambdas.
- **Logs:** starter Lambda + each step Lambda + execution history; cid passed in the state input.
- **Local tests:** step Lambdas yes; the workflow needs the `TestState` API (AWS account). Step Functions Local is
  unsupported.
- **Module 8:** a Task with `TimeoutSeconds: 5` + `Catch` -> `R-NOMODEL`, visible in the graph.
