# M6 Lab 1 - SQS by hand (chandra)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null` — the first receive made the message invisible for the queue's 10 s visibility timeout. It still exists, it just can't be delivered again until the timeout expires (or is deleted). |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"`, then `"3"` — each receive after the 10 s wait incremented the counter by one. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | The 4th receive returned `null` and the message had moved to the scratch DLQ: `ApproximateNumberOfMessages` on `$SDLQ` was `1`. The deciding setting is `maxReceiveCount: 3` in the queue's RedrivePolicy — after 3 receives without a delete, SQS moved it. |
| 4 | After the redrive: receive count, correlation_id — what changed, what didn't? | `start-message-move-task` → `COMPLETED, moved: 1`. Back in the source queue the body was unchanged (`evt-SCRTCH-01`) and `ApproximateReceiveCount` reset to `"1"`. Observed wrinkle: `MessageAttributes.correlation_id` read back as `null` in my query — the body survived the round-trip but I didn't see the attribute come back, so the cid would need to be re-derived at the consumer (message attributes are supposed to be preserved by a move task; this one wasn't present on re-receive — treating it as "assume nothing survived but the body"). |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 4th send returned the **same MessageId and SequenceNumber** as the 1st (`72e7e5d0-… / 18906548346491375616`) — a silent dedup, no new message. `ApproximateNumberOfMessages` on `$SFIFO` = `3`, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders only **within** a message group. A1 was received but never deleted, so group `A` stays locked (its messages are in-flight) and A2 can't be delivered yet. Group `B` is independent, so B1 came next. Third receive = `None` because the only remaining message (A2) was blocked behind un-deleted A1. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | **30 s**. Six times the worst-case processing time leaves headroom for cold start, retries inside the handler, and clock/queue jitter — without making genuinely dead messages wait so long that the DLQ fills slowly. |

## One sentence each

- At-least-once means: a message can be delivered more than once (redeliveries after visibility expiry, producer retries), so the consumer must be idempotent and dedup by `event_id`.
- A DLQ is for: parking messages that fail processing `maxReceiveCount` times — poison messages stop looping, stay inspectable, and don't starve the healthy queue.
- A redrive is safe only after: the failure cause is fixed (or confirmed transient) — otherwise the same poison messages just burn through the receive count and land back in the DLQ.
