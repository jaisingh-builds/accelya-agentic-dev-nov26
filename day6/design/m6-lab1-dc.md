# M6 Lab 1 - SQS by hand (dc)

Fill each answer from what your terminal printed, not from the slides.
Run on 2026-12-01, standard sandbox ...9883, scratch queues of stack `accelya-m6-dc`.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive (`receives "1"`, cid `dc-d6-s01`) made the message **invisible** for the queue's 10 s visibility timeout. It's still on the queue, just hidden from other consumers until the timeout ends or someone deletes it. Nobody deleted it. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` then `"3"` (each 11 s apart, after the visibility timeout ran out). Every receive counts as a delivery attempt, even without processing. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | The 4th receive returned `null`, and the scratch DLQ showed **1** message. The queue's **redrive policy `maxReceiveCount: 3`** moved it to the DLQ when a 4th delivery would have exceeded 3 receives. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | Move task `COMPLETED, moved 1`. Back on the source queue: **receive count reset to `"1"`** (changed: it's a fresh delivery), **body and `correlation_id` `dc-d6-s01` unchanged** (message attributes travel with the message, so the trail survives a DLQ round trip). |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 4th send (group A, dedup `a1`) returned the **same MessageId `a4a7e346-…` and the same SequenceNumber `18906547677461231616`** as the 1st send: SQS accepted it but didn't store a copy (5-minute dedup window). `ApproximateNumberOfMessages` = **3**, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders **within a message group only**. While A1 is in flight (received, not deleted), group A is **locked**: A2 can't be delivered until A1 is deleted or its visibility timeout ends. Group B is independent, so B1 came next. The 3rd receive found nothing deliverable (A locked, B locked behind in-flight B1), hence `None`. For refunds, group = `pnr`, so one PNR's events are processed strictly in order while other PNRs carry on. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | **30 s** (6 × 5 s). The timeout must outlast the slowest processing *including* Lambda's batching window and retries inside the batch, or the message becomes visible again and a second consumer processes it in parallel. AWS's guidance for an SQS event source is at least 6× the function timeout. |

## One sentence each

- At-least-once means: every message is delivered one or more times, so the consumer must be idempotent (a repeat `event_id` must not produce a second refund decision).
- A DLQ is for: messages that failed `maxReceiveCount` times, kept out of the main queue's way so a human can read the cause instead of the queue retrying a poison message forever.
- A redrive is safe only after: the root cause is fixed and deployed (otherwise the messages just fail again and return to the DLQ), and the consumer is idempotent, since a redriven message may already have been partly processed.
