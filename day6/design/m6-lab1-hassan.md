# M6 Lab 1 - SQS by hand (hassan)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive (receives `1`, cid `hassan-d6-s01`) did not delete the message, it hid it for the scratch queue's 10 s visibility timeout, so nothing was visible to the second receive. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` then `"3"` - each 11 s wait let the visibility timeout expire and the same message came back with the count incremented. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | The 4th receive returned `null`; the scratch DLQ showed `ApproximateNumberOfMessages = 1`. The source queue's redrive policy `maxReceiveCount = 3` moved it on the receive after the 3rd. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | Move task `COMPLETED`, moved `1`. Back on the source queue: receive count reset to `1` and a new MessageId (`9f7b5f68-...` became `cafe8c5b-...`); body and correlation_id `hassan-d6-s01` unchanged. Trace by correlation_id, never by MessageId. |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The same MessageId and SequenceNumber as the 1st send (`4ac132f2-...`, seq `18906547942885359872`) - accepted but deduplicated inside the 5-minute window. `ApproximateNumberOfMessages = 3` (A1, A2, B1). |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders only within a message group. While A1 is in flight (received, not deleted) group A is locked, so A2 can't be delivered; group B is independent, so B1 came out. The third receive got `None`. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s. AWS guidance for a Lambda SQS event source is visibility timeout >= 6x the function timeout, so retries, throttling and batch processing time don't make a message reappear (and get processed twice) while the first invocation is still working on it. |

## One sentence each

- At-least-once means: every message is delivered one or more times, so the consumer must be idempotent (dedupe on `event_id`) because a duplicate delivery is normal, not an error.
- A DLQ is for: parking messages that failed `maxReceiveCount` times so a poison message stops blocking and burning retries, and a human can inspect it.
- A redrive is safe only after: the cause of the failure is fixed and deployed (and the consumer is idempotent), otherwise the messages just fail their way back into the DLQ.
