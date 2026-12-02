# M6 Lab 1 - SQS by hand (dheeraj)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive (count 1, cid `dheeraj-d6-s01`) made the message invisible for the queue's 10 s visibility timeout; it wasn't deleted, just hidden. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` and `"3"` - each 11 s wait let the timeout expire and the message reappear. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | In the scratch DLQ (`ApproximateNumberOfMessages` = 1); the 4th receive returned `null`. The redrive policy's `maxReceiveCount = 3` moved it. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | Move task COMPLETED, moved 1. Receive count reset to `"1"` and the MessageId changed (`5d2f009f…` -> `33c907ee…`); the body and correlation_id `dheeraj-d6-s01` were unchanged. |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 1st send's MessageId again (`da3cd113…`) - accepted but deduplicated. 3 messages on the queue (A1, A2, B1). |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | Order is kept per message group. A2 is behind A1 in group A, and A1 was still in flight (received, not deleted), so group A was blocked; group B was independent, so B1 came next. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s (6 x 5 s). AWS's guidance for a Lambda SQS consumer: room for retries and batching inside one receive, so a slow but healthy run doesn't let the message reappear and be processed twice. |

## One sentence each

- At-least-once means: every message is delivered, but it can arrive more than once (a timeout or a redrive makes it reappear), so the consumer must be idempotent on the event's own id.
- A DLQ is for: holding messages that failed `maxReceiveCount` times, so one bad message stops blocking or looping and a human can look at it.
- A redrive is safe only after: the root cause is fixed and deployed - and because a redriven message gets a new MessageId, the consumer must dedupe on `event_id`, never on MessageId.
