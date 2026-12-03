# Lab 1 · Part 0 output: two refund-decider designs (rohitb)

Prompt: `day7/prompts/m7-prompts.md` Part 0. Inputs: `docs/REFERENCE_ARCHITECTURE.md` hop 5 (5a-5h), §5, §10;
`day7/src/decider/handler.py` docstring. No recommendation: the choice goes in `m7-lab1-rohitb.md`.

## A. Direct Consumer

```python
# Lambda on the FIFO queue (event source mapping, batch size 10, ReportBatchItemFailures)
def handler(batch):
    archive.archive_batch(firehose, raw_records(batch))           # 5a, raises -> whole batch retried
    return SqsFifoPartialProcessor(skip_group_on_error=True).process(batch, record_handler)

def record_handler(rec):
    cid = rec.attributes.correlation_id or mint()
    event, err = contract.validate(rec.body)                       # 5c
    if err == "schema": quarantine(rec); emit(R_INVALID); return
    if err: log("event.rejected"); return
    seen = store.get_idempotency(event.event_id)                   # 5b
    if seen: handle_duplicate_conflict_or_reemit(seen); return
    booking = ref.booking(event.ticket_number)                     # 5d, BookingNotFound -> raise
    ticket = store.get_ticket(event.ticket_number)
    d = decide(event, ticket, booking, ref)                        # 5e, pure
    store.commit(event, d, ticket.version)                         # 5f, TransactWriteItems
    emitter.emit(record(d))                                        # 5g Firehose + SNS
    store.mark_emitted(event.event_id)                             # 5h
    # any exception: log event.retrying / event.dead_lettering, re-raise -> record + rest of PNR return to queue
```

Resources: SQS FIFO + DLQ (maxReceiveCount 5), 1 Lambda, 2 DynamoDB tables, 2 Firehose streams, SNS topic, S3 bucket, DLQ alarm.

## B. Orchestrator

```python
# Lambda on the FIFO queue only starts a workflow per event
def starter(batch):
    archive.archive_batch(firehose, raw_records(batch))           # 5a
    for rec in batch:
        sfn.start_execution(stateMachineArn=SM, name=event_id_or_msg_id(rec),   # name = dedup within 90 days
                            input={"body": rec.body, "correlation_id": cid(rec)})
    # message deleted when the batch returns: the queue's job ends here

# State machine (ASL), one execution per event
Validate      : Lambda  contract.validate  -> Choice(schema -> Quarantine, ok -> Idempotency)
Quarantine    : S3 PutObject (direct integration) -> EmitInvalid
Idempotency   : DynamoDB GetItem (direct)  -> Choice(seen -> DuplicatePath, new -> LoadBooking)
LoadBooking   : Lambda  ref.booking + get_ticket   Retry [BookingNotFound] x4 backoff, Catch -> Failed
Decide        : Lambda  decide()  (pure)
Commit        : DynamoDB TransactWriteItems (direct)  Retry [TransactionCanceled] x2, Catch -> Failed
Emit          : Firehose PutRecord + SNS Publish (direct, parallel)
MarkEmitted   : DynamoDB UpdateItem (direct)
Failed        : Fail state  -> CloudWatch alarm on ExecutionsFailed
```

Resources: SQS FIFO + DLQ, starter Lambda, Step Functions state machine (Standard or Express) + IAM role,
3 step Lambdas, 2 DynamoDB tables, 2 Firehose streams, SNS topic, S3 bucket, alarms on the DLQ and on failed executions.

## The six questions

| # | Question | A. Direct Consumer | B. Orchestrator |
|---|---|---|---|
| 1 | How is per-PNR order kept? | The FIFO message group is locked while the Lambda holds a record; 02 is not delivered until 01 is deleted or dead-lettered. | Only up to the starter: an async `StartExecution` returns immediately and the message is deleted, so 01 and 02 can run at the same time. Keeping order needs `StartSyncExecution` (Express, max 5 min) or a per-ticket lock. |
| 2 | What happens to a message when step 4 fails? | The record raises; it and the rest of its PNR group go back to the queue; after 5 receives, the DLQ. | The message is already deleted. The step's Retry runs inside the execution; after the retries, the execution fails. The SQS DLQ never sees it: recovery is a redrive of the failed execution. |
| 3 | What does one event cost? | One Lambda invocation per batch (up to 10 events) + DynamoDB/Firehose/SNS calls. | The same service calls + 1 starter invocation per batch + about 8-10 state transitions per event (Standard is billed per transition; Express per request and duration) + step Lambda invocations. |
| 4 | Where do the logs for one event live? | One log group; every line has correlation_id, message_id, attempt. | The starter's log group, each step Lambda's log group and the execution history; correlation_id must travel in the execution input. |
| 5 | How would you test it locally? | Plain Python with fakes for DynamoDB, Firehose, SNS, S3 (the 18 handler tests). | Each step Lambda with fakes, plus the state machine in Step Functions Local or with mocked service integrations. |
| 6 | What changes in Module 8 when a model call is added? | One more call inside the Lambda: its timeout and the queue's visibility timeout grow, and a slow model holds the PNR group. | One more Task state with its own TimeoutSeconds, Retry and Catch; the Lambda timeouts don't change. |
