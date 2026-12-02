# M6 Lab 1 - SQS by hand (rohitb)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive made the message invisible for the 10 s visibility timeout; it was not deleted, just hidden. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` and `"3"` (each 11 s apart, after the timeout expired). |
| 3 | Where was the message after the 4th receive? Which setting decided that? | On the scratch DLQ (depth 1); the 4th receive returned `null`. The redrive policy's `maxReceiveCount` = 3 moved it. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | Move task COMPLETED, moved 1. Receive count reset to `"1"`; body and `correlation_id` (`rohitb-d6-s01`) unchanged. |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 1st send's MessageId and SequenceNumber again (deduplicated within the 5-minute window). Queue depth 3, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders within a message group only. A1 is in flight (invisible), so group A is locked until A1 is deleted or its timeout ends; group B is independent, so B1 is delivered. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s. AWS guidance for a Lambda event source is 6x the function timeout, so a batch's retries and throttling never make a message visible again while it is still being processed (that would mean a duplicate). |

## One sentence each

- At-least-once means: every message is delivered one or more times, so the consumer must be idempotent (here on `event_id`).
- A DLQ is for: messages that keep failing after `maxReceiveCount` attempts, parked so they stop blocking their group and can be inspected.
- A redrive is safe only after: the root cause is fixed and deployed, otherwise the messages just fail again and return to the DLQ.
