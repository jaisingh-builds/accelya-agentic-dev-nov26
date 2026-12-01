# M6 Lab 1 - SQS by hand (akhil)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | It returned the body again (`{"event_id":"evt-SCRTCH-01"}`) instead of the expected null - on a nearly-empty queue a second long-poll can catch the message while it's still "in flight" to me, or after a very short visibility gap. The mechanics are still right: a message is invisible to *other* consumers during its visibility timeout; receiving is not deleting. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | "3" on the visible re-receive, then `null` twice - the message was already gone (redriven to the DLQ after maxReceiveCount 3). The "Approximate" is literal: SQS counts are eventually consistent. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | In `accelya-m6-akhil-scratch-dlq` (ApproximateNumberOfMessages = 1). `maxReceiveCount = 3` on the source queue's redrive policy decided it - 3 receives without a DeleteMessage = poison, move it. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | `start-message-move-task` -> COMPLETED, moved 1. Next receive: `receives=1` (reset - it's a fresh delivery on the source queue) but `correlation_id=akhil-d6-s01` unchanged (message attributes survive the move; it's the same message). |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 4th send returned the SAME MessageId as the 1st (`8da30ee5-...`) and the same SequenceNumber - the deduplication id `a1` made it a no-op. Queue held **3** messages, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO guarantees order only WITHIN a message group. A1 and A2 share group A: while A1 is in-flight (not yet deleted), A2 stays blocked so the group can't be read out of order. B1 is a different group - free to go immediately. Third receive = None because A2 was still behind in-flight A1. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s. Rule of thumb is ~6x the max processing time: if the consumer stalls partway (GC, throttled S3 call), the message must not reappear and get processed by someone else mid-flight. Too long is also wrong - a genuinely dead consumer holds the message hostage until the timeout, delaying retries. |

## One sentence each

- At-least-once means: every message is delivered at least once, but it CAN arrive twice - the consumer must be idempotent (here: deduplication-id / event_id), not assume uniqueness.
- A DLQ is for: quarantining poison messages that keep failing after maxReceiveCount, so they stop blocking (FIFO: stop blocking their whole group) and a human can inspect them.
- A redrive is safe only after: the root cause is fixed (here we redeployed accepting schema 1.1 first) - otherwise the message just consumes its maxReceiveCount again and lands straight back in the DLQ.
