# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `shoaib`  ·  Assistant used: `Claude Code`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0  ·  Date: 2026-12-02

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.
The two variants the assistant produced are in the appendix (A1, A2). "Step 4" is read as **commit** (5f), the fourth
call in the prompt's order validate, idempotency, decide, commit, emit.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | **5**: the FIFO event source mapping won't hand the decider the next message of a group until the current batch's record succeeds or is returned; `skip_group_on_error=True` sends 01 and every later record of that PNR back together. | **1** (async `StartExecution`) / **3** (sync Express): `StartExecution` returns once the run has started, the Lambda returns, SQS deletes 01, so 02 can be decided while 01's workflow is still running. Order holds only if the Lambda blocks on `StartSyncExecution` (Express only). |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | **5**: `CommitConflict` → back to 5b up to 3 times, then raise → `event.retrying` / `event.dead_lettering` line; the record **and the later records of the same PNR** go back to the queue; after `maxReceiveCount = 5` they move to the FIFO DLQ together, in order; other PNRs carry on. | **2**: async: the message is already deleted, so the queue's redrive and DLQ never see the failure. The run ends FAILED in Step Functions and later events of that PNR keep going. Recovery needs `Retry`/`Catch` in the ASL plus an EventBridge rule on FAILED runs: a second dead-letter path. Sync Express: the Lambda sees FAILED and raises, which brings back A's behaviour at extra cost. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | **5**: about 1.5 M events/month means at most 1.5 M Lambda requests (fewer when batches hold more than one record) ≈ **$0.30** in request charges + about 150 k GB-s of duration (512 MB × ~200 ms) ≈ **$2.50**. No orchestration charge. | **2**: Standard: ~8 transitions/event × 1.5 M = 12 M transitions × $0.025 per 1,000 ≈ **$300/month**, plus 5 step Lambdas/event = 7.5 M requests (≈ $1.50) plus their duration. Express: $1.00 per million runs ≈ $1.50 + Express duration, but the starter Lambda also pays for the whole time it waits. DynamoDB/Firehose/SNS cost the same in both. |
| 4 | One event's logs: one place, one correlation_id? | **5**: one log group (`/aws/lambda/accelya-m7-<id>-refund-decider`); Powertools `append_keys(correlation_id, boundary)` puts it on every line; `trail.py` and the Lab 4 query read one group. | **2**: the starter Lambda + 5 step Lambda log groups + the run history (Standard: run history via the API; Express: only what is sent to CloudWatch Logs if logging is turned on). correlation_id must travel in the state input and be re-applied by every step. The dead-letter trail would need a query across all of those groups. |
| 5 | Local tests without AWS | **5**: plain modules with fakes injected at module level (firehose, store, emitter); `day7/tests/run_tests.py` already runs the 18 decider + 24 decide cases with no AWS. | **3**: each step Lambda is unit-testable the same way, but the ASL (Choice, Retry, Catch, the R-CONFLICT branch) is the logic, and it only runs in Step Functions: `TestState` is an AWS API call; Step Functions Local is a Docker emulator (check its current support status before relying on it). |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | **3**: one extra call inside 5e with an explicit timeout and an R-NOMODEL fallback in code; a time-budget check per record (deadline → R-NOMODEL, too little time left → return to SQS). The **deployed** template (`Timeout: 5`, `VisibilityTimeout: 30`) must rise to the reference values (30 s / 180 s) first, or the first slow call times out the whole batch. | **4**: the model becomes its own Task state with `TimeoutSeconds` and a `Catch` → R-NOMODEL: declarative and visible in the graph. But with sync Express the starter Lambda still waits for the full run, so its timeout and the visibility timeout must still cover the model's worst case: the time-budget problem moves, it doesn't go away. |
|   | **Total (/30)** | **28** | **14** (async) / ~**18** (sync Express) |

**Choice:** `A` (Direct Consumer)

**The one fact that decided it:** `StartExecution` returns as soon as the run has started, so the Lambda succeeds
and SQS deletes the message while the workflow is still running. Per-PNR FIFO order and the DLQ path (hop 3, Lab 4)
are lost. Getting them back means a synchronous Express run with the Lambda waiting, which pays for the same seconds
twice and adds a 5-minute ceiling, to orchestrate what `docs/REFERENCE_ARCHITECTURE.md` §10 calls "a single decision
step".

**What the assistant got wrong or left out (at least one):**
- Variant B's main path (A2) uses async `StartExecution` and mentions the order-preserving sync Express version only
  in a comment, so the default design quietly breaks per-PNR order. The FIFO queue only orders deliveries to the
  Lambda, and the Lambda has finished before the workflow does.
- The cost figures are list-price estimates (Lambda $0.20/M requests, Standard $0.025 per 1,000 transitions, Express
  $1.00/M runs). The transitions per event (~8) depend on the final ASL, and Express duration pricing was not checked:
  verify on the AWS pricing pages before quoting.
- Neither variant's resource list flags that `day7/template.yaml` deploys `Timeout: 5` / `VisibilityTimeout: 30`, while the
  reference doc (hop 2 and hop 5) specifies 30 s / 180 s. Fine for Module 7, but must change before Module 8.

**When I would choose the other one:** when the work becomes a real multi-step, long-running process, for example a
refund that waits hours for a human reviewer's outcome (H1) before paying, or calls several slow external systems
with their own retry policies. A Standard workflow with `.waitForTaskToken` can wait up to a year with a full run
history, and each event's per-event cost is small next to the minutes or hours it runs. Even then, keep the FIFO
decider in front, and start the workflow only *after* the decision is committed, so ordering stays with the queue.

---

## Appendix A1 · Direct Consumer (assistant's variant)

```python
# one Lambda on refund-events.fifo; ESM: batch 10, ReportBatchItemFailures, MaximumConcurrency 5
def handler(event, ctx):
    archive.archive_batch(firehose, ARCHIVE, [archive_line(r) for r in event["Records"]])   # 5a, raise -> whole batch back
    proc = SqsFifoPartialProcessor(skip_group_on_error=True)                                # PNR order on failure
    return process_partial_response(event, record_handler, proc, ctx)

def record_handler(r):
    cid = correlation_id(r); logger.append_keys(correlation_id=cid, attempt=receive_count(r))
    try:
        ev, err = contract.validate(r["body"], VALIDATE)                    # 5c
        if err: return quarantine_or_reject(err, r)
        contract.check_version(ev, CFG.accepted_versions)                   # raises -> retry -> DLQ
        for _ in range(3):
            prior = store.get_idempotency(ev["event_id"])                   # 5b
            if prior: return handle_prior(prior, sha(ev))                   # skip / re-emit stored / R-CONFLICT
            booking = REF.booking(ev["ticket_number"])                      # 5d, BookingNotFound -> raise
            ticket = store.get_ticket(ev["ticket_number"])
            d = decide.decide(ev, ticket, booking, REF)                     # 5e, pure
            rec = record(ev, d, cid)
            try:
                store.commit(ev["event_id"], sha(ev), rec, ticket, d)       # 5f, one TransactWriteItems
                break
            except CommitConflict:
                continue
        else:
            raise CommitConflict()
        emitter.emit(rec); store.mark_emitted(ev["event_id"])               # 5g, 5h
        logger.info("refund.decided", extra=...)
    except Exception as e:
        logger.error("event.dead_lettering" if last_attempt(r) else "event.retrying", extra=error_keys(e))
        raise
```
Resources: SQS FIFO + FIFO DLQ, 1 Lambda + ESM, 2 DynamoDB tables, 2 Firehose → S3, SNS, CloudWatch alarms.
(Exactly the stack deployed in Lab 0.)

## Appendix A2 · Orchestrator (assistant's variant)

```python
# starter Lambda on refund-events.fifo
def handler(event, ctx):
    archive.archive_batch(...)                                              # 5a stays here
    for r in event["Records"]:
        sfn.start_execution(stateMachineArn=SM, name=r["messageId"],        # name = idempotent start
                            input=json.dumps({"body": r["body"], "cid": correlation_id(r)}))
    # returns -> SQS deletes the batch; the workflows run on their own
    # (order-preserving variant: sfn.start_sync_execution on an EXPRESS machine, raise if status != SUCCEEDED)
```
```text
StateMachine (ASL):
  Validate      Task  lambda:validate        Catch(InvalidEvent) -> Quarantine -> EmitReject -> End
  Idempotency   Task  dynamodb:getItem       (direct integration)
  Prior?        Choice  found+same sha+emitted -> End;  found+same sha -> ReEmit;  found+other sha -> Conflict
  LoadState     Task  lambda:load_booking_and_ticket   Retry(BookingNotFound, 5x, backoff)
  Decide        Task  lambda:decide          (pure)
  Commit        Task  dynamodb:transactWriteItems? -> not a direct optimized integration: lambda:commit
                Retry(CommitConflict -> back to Idempotency, max 3)   Catch(States.ALL) -> Failed
  Emit          Parallel [ firehose:putRecord (SDK integration), sns:publish (optimized integration) ]
  MarkEmitted   Task  dynamodb:updateItem
```
Resources: everything in A1 + a state machine (Standard or Express) + its IAM role + 4-5 step Lambdas (the sandbox
limit is 10 Lambdas for the whole course) + an EventBridge rule on FAILED runs for alerting + a log group for
Express runs.
