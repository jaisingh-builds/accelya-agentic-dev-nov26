# Lab 1 · Part 0 output: two processor patterns for the refund decider

Assistant: Claude Code (Opus 5.5) · Prompt: `day7/prompts/m7-prompts.md` Part 0 · Inputs: `docs/REFERENCE_ARCHITECTURE.md`
(hop 5, §5, §10), `day7/src/decider/handler.py` docstring. No recommendation here: the choice is in `m7-lab1-hassan.md`.

Common to both: API Gateway -> SQS FIFO `refund-events.fifo` (`MessageGroupId = pnr`, `maxReceiveCount = 5`) -> DLQ,
DynamoDB `refund-idempotency` + `ticket-state`, Firehose `refund-archive` + `refund-decisions`, SNS `refund-notifications`.

## A. Direct Consumer

```python
# one Lambda on the FIFO queue; batch size 10, ReportBatchItemFailures
def handler(sqs_event, context):
    archive.archive_batch(firehose, ARCHIVE_STREAM, [archive_line(r, cid(r)) for r in sqs_event["Records"]])  # 5a
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)   # a failed PNR skips only its own later records
    return process_partial_response(sqs_event, record_handler, processor, context)

def record_handler(record):
    event, err = contract.validate(record["body"], VALIDATE)           # 5c
    if err: return reject_or_quarantine(err, record)
    contract.check_version(event, CFG.accepted_versions)               # raises -> retry -> DLQ
    sha = canonical_sha256(event)
    for _ in range(3):
        seen = store.get_idempotency(event["event_id"])                # 5b
        if seen: return handle_seen(seen, sha, event)                  # conflict / skip / re-emit stored
        booking = REF.booking(event["ticket_number"])                  # 5d (BookingNotFound -> retry)
        ticket = store.get_ticket(event["ticket_number"])
        d = decide.decide(event, ticket, booking, REF)                 # 5e: pure
        record_ = decision_record(event, d)
        try:
            store.commit(..., advance=d.refund_rule_id != "R-STALE")   # 5f: one TransactWriteItems
            break
        except CommitConflict:
            continue                                                   # back to 5b
    else:
        raise CommitConflict(event["event_id"])
    emitter.emit(record_)                                              # 5g
    store.mark_emitted(event["event_id"])                              # 5h
    # any raise above: log event.retrying / event.dead_lettering, re-raise -> record + rest of PNR return to SQS
```

Resources: 1 Lambda (+ role, log group), the event source mapping. Nothing else beyond the common set.

## B. Orchestrator (Step Functions)

```python
# Lambda on the FIFO queue: one workflow per record
def handler(sqs_event, context):
    archive.archive_batch(...)                                          # 5a stays here: raw, before any logic
    processor = SqsFifoPartialProcessor(skip_group_on_error=True)
    return process_partial_response(sqs_event, start_one, processor, context)

def start_one(record):
    # B1 async (Standard): sfn.start_execution(name=event_id, input=body) -> returns at once, message deleted
    # B2 sync (Express):   must WAIT, or per-PNR order is lost
    out = sfn.start_sync_execution(stateMachineArn=EXPRESS_ARN, input=record["body"])
    if out["status"] != "SUCCEEDED":
        raise WorkflowFailed(out["status"])                             # message + rest of PNR return to SQS

# state machine (ASL, sketched)
#   Validate      Task: Lambda validate          Catch Invalid -> QuarantineAndReject
#   Idempotency   Task: dynamodb:getItem         Choice: new / duplicate / conflict / re-emit
#   LoadState     Task: dynamodb:getItem (ticket) + Lambda booking lookup
#   Decide        Task: Lambda decide (pure)     Retry: none (pure)
#   Commit        Task: Lambda commit (TransactWriteItems)  Catch CommitConflict -> Idempotency (max 3 loops)
#   Emit          Parallel: firehose:putRecord, sns:publish
#   MarkEmitted   Task: dynamodb:updateItem
#   Fail states raise -> sync caller sees FAILED
```

Resources: queue Lambda + 3-4 step Lambdas (decide, validate, commit, booking) against a **10-function course limit**,
1 state machine + its IAM role (states:StartSyncExecution, lambda:InvokeFunction, dynamodb:*Item on two ARNs,
firehose:PutRecord, sns:Publish), a CloudWatch log group for Express logging.

## Answers to the six questions

| Question | A. Direct Consumer | B. Orchestrator |
|---|---|---|
| Per-PNR order | FIFO holds the group until the Lambda returns; `skip_group_on_error` keeps a failed PNR's later records back | B1 async `StartExecution`: lost, the Lambda returns before the work is done. B2 `StartSyncExecution` (Express only): kept, the Lambda waits |
| Step 4 fails | Exception -> record and later records of that PNR return to SQS; after 5 receives they go to the DLQ in order | B1: message already deleted; retries/failures live only in the workflow, DLQ never sees them. B2: Lambda raises on non-SUCCEEDED, same as A |
| Cost at 50,000/day (1.5 M/month) | Lambda only: ~1.5 M record-handlings, ≤1.5 M requests (fewer with batching) ≈ $0.30 requests + ~$2.50 duration (512 MB × 0.2 s) per month | B1 Standard: ~8 transitions × 1.5 M = 12 M × $25/M ≈ **$300/month**. B2 Express: 1.5 M × $1/M + duration ≈ $2, plus ~5 extra Lambda invokes per event and the queue Lambda billed while it waits ≈ **$10-15/month** |
| One event's logs | One log group, filter on `correlation_id` | Queue Lambda log group + each step Lambda's log group + workflow logs/history; correlation_id must be threaded through every state's input |
| Local tests | Plain unit tests with fakes (`day7/tests`): no AWS | Step Lambdas unit-testable; the workflow itself needs the TestState API (an AWS call) or mocks |
| Module 8 model call | One more call inside 5e: 1 s connect + 2 s read, no retry, `R-NOMODEL` on failure; must fit the 30 s function timeout | One more Task state with `TimeoutSeconds` + Catch -> `R-NOMODEL`; extra transition (Standard cost); queue Lambda's timeout must still cover the whole sync workflow |
