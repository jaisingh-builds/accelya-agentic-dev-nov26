# M6 Lab 1 - SQS by hand (gg6)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive made the message invisible for the scratch queue's 10 s visibility timeout. It was not deleted, only hidden, so no one else could receive it until that timer ran out. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` and `"3"`, each read 11 s after the previous receive, once the message had become visible again. Nobody deleted it, so every receive counted as another failed attempt. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | In the scratch DLQ: the 4th receive returned `null` and the DLQ depth was `1`. The queue's `RedrivePolicy` with `maxReceiveCount: 3` moved it once a 4th receive was attempted after 3 failures. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | The receive count was reset to `1`. The body (`evt-SCRTCH-01`) and the `correlation_id` attribute (`gg6-d6-s01`) were unchanged, so the event's history can still be traced across the DLQ round trip. Note: the first move task, started seconds after the message reached the DLQ, reported `COMPLETED` with 0 moved (`ApproximateNumberOfMessagesToMove: 0`). A second task a few minutes later moved it (DLQ depth `0`). Check the DLQ depth before trusting a redrive. |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The same MessageId and SequenceNumber as the 1st send (`29a302da-…`): SQS accepted the call but treated it as a duplicate within the 5-minute deduplication window. Queue depth: `3`, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders messages within a message group, not across groups. While A1 is in flight (received but not deleted), group A is locked, so A2 cannot be delivered until A1 is deleted or its visibility timeout ends. Group B is independent, so B1 was delivered next, and the 3rd receive found nothing available. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s, as the template sets for `refund-events.fifo`. AWS recommends at least 6x the function timeout for an SQS-triggered Lambda: the poller can retry a throttled or failed invocation, and a batch can wait before it runs, all while the message is invisible. If the timeout is too short, the message reappears while it is still being processed, and it gets handled twice. |

## One sentence each

- At-least-once means: every message is delivered one or more times, so a consumer can see the same event again (after a timeout, a failure or a redrive) and must be idempotent, for example by keying on `event_id`.
- A DLQ is for: parking messages that failed `maxReceiveCount` times so they stop blocking or wasting retries, while keeping them (14 days here) for a person to diagnose.
- A redrive is safe only after: the root cause is fixed and deployed (for example, the consumer now accepts the event), and you have checked how the replayed, now older, events will interact with newer ones already processed.
