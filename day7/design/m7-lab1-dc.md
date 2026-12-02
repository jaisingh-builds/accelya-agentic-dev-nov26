# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `dc`  ·  Assistant used: `Claude Code`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

## A. Direct Consumer: sketch

```python
# one Lambda, event source = refund-events.fifo (batch 10, ReportBatchItemFailures)
def handler(event):
    archive_batch(event.Records)                   # 5a, raise -> whole batch back
    return fifo_partial(event, record_handler)     # SqsFifoPartialProcessor(skip_group_on_error=True)

def record_handler(rec):
    cid = rec.attr.correlation_id or mint()
    ev, err = validate(rec.body)                   # 5c
    if err: quarantine(); emit(R-INVALID); return
    check_version(ev)                              # raise -> retry -> DLQ
    for _ in range(3):
        stored = idem.get(ev.event_id)             # 5b
        if stored: return duplicate_or_reemit(stored)
        booking = ref.booking(ev.ticket)           # 5d, raise BookingNotFound -> retry
        ticket = tickets.get(ev.ticket)
        d = decide(ev, ticket, booking, ref)       # 5e pure
        try: store.commit(...); break              # 5f one TransactWriteItems
        except CommitConflict: continue
    else: raise CommitConflict
    emit(record); idem.mark_emitted()              # 5g, 5h
    log("refund.decided")
```
Resources: 1 Lambda, FIFO queue + DLQ, 2 DynamoDB tables, 2 Firehose streams, SNS topic, S3 bucket, log group.

## B. Orchestrator: sketch

```python
# Lambda "starter" on refund-events.fifo; one Step Functions execution per event
def starter(event):
    archive_batch(event.Records)
    for rec in event.Records:                      # per-PNR order: must WAIT for each execution
        out = sfn.start_sync_execution(            # Express only; Standard has no sync start from Lambda
            stateMachineArn=SM, name=rec.messageId, input={"body": rec.body, "cid": cid})
        if out.status != "SUCCEEDED": fail(rec)    # -> batchItemFailures, rest of the group skipped

# state machine (ASL), states:
#  Validate   (Lambda)            -> Choice: invalid -> Quarantine (S3 PutObject integration) -> EmitInvalid
#  CheckIdem  (DynamoDB GetItem)  -> Choice: dup / reemit / new
#  GetBooking (Lambda or DDB GetItem on a bookings table)  Retry: BookingNotFound x N
#  GetTicket  (DynamoDB GetItem)
#  Decide     (Lambda, pure decide())
#  Commit     (DynamoDB TransactWriteItems via SDK integration)  Catch TransactionCanceled -> CheckIdem (max 3)
#  Emit       (Parallel: Firehose PutRecord + SNS Publish integrations)
#  MarkEmitted(DynamoDB UpdateItem)
```
Resources: starter Lambda + 2-3 task Lambdas, Express state machine + its IAM role + its log group, plus everything A has.

## Review

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | 5: the FIFO group is locked while 01 is in flight, and `skip_group_on_error` returns 02 if 01 fails. Order comes from SQS for free. | 2: order holds only if the starter **waits** (`StartSyncExecution`, Express only). An async `StartExecution` returns at once, so 01 and 02 run in parallel and order is lost. |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | 5: `BookingNotFound` raises, the record and the rest of its PNR go back to the queue, retried up to `maxReceiveCount` (5), then the DLQ. Other PNRs carry on. | 3: the Step Functions `Retry` handles it inside the execution. When retries run out, the starter must map FAILED to `batchItemFailures`. That gives two retry layers (state machine + SQS) to reason about, and the receive count no longer equals the attempt count. |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | 5: about 1.5M records a month. Lambda requests $0.20 per million, and batches of up to 10 records share one invocation. Plus about 4 DynamoDB reads and 1 transaction per event. Under $5 a month for Lambda. | 3: Express costs $1.00 per million executions plus duration (1.5M is about $1.50 + GB-s), plus the starter and task Lambdas. **Standard** costs $0.025 per 1,000 transitions: about 9 transitions × 1.5M = 13.5M, about **$340 a month**. |
| 4 | One event's logs: one place, one correlation_id? | 5: one log group, every line carries `correlation_id`, `message_id`, `attempt`. The Lab 4 trail query reads it. | 2: logs spread over the starter, 2-3 task Lambdas and the state machine's execution history. Direct service integrations (DynamoDB, SNS) write **no** application log line, so the cid must be passed and logged by hand. |
| 5 | Local tests without AWS | 5: plain Python with fakes, `run_tests.py` gives 24/24 + 18/18 in seconds. | 2: the task Lambdas test locally, but the ASL (Choice, Retry, Catch, the conflict loop) needs Step Functions Local or a deployed stack. |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | 3: the Lambda timeout and the queue visibility timeout grow (visibility ≥ 6 × function timeout). A slow model holds the whole batch and the PNR. | 4: add one Task state with its own `TimeoutSeconds` and `Retry`. Express executions are limited to 5 minutes, so it fits; the change stays visible in the graph. |

**Choice:** `<dc: A or B - your call>`

**The one fact that decided it:** `<dc>`

**What the assistant got wrong or left out (at least one):** `<dc: check the cost and Express/Standard claims against the AWS pricing pages>`

**When I would choose the other one:** `<dc>`
