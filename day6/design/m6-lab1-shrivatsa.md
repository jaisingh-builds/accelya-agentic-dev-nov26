# M6 Lab 1 - SQS by hand (shrivatsa)

Fill each answer from what your terminal printed, not from the slides.

Run on the standard sandbox, stack `accelya-m6-shrivatsa`, scratch queues only (no consumer), 2026-12-02.
Standard scratch queue: visibility timeout 10 s, maxReceiveCount 3, DLQ = scratch DLQ.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | `null`. The first receive made the message invisible for the 10 s visibility timeout, so no other receive can see it while a consumer is "working" on it. The message was not lost and was not deleted. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | `"2"` after waiting 11 s, `"3"` after another 11 s. Nothing deleted the message, so SQS treated each receive as a failed attempt and handed it out again when the timeout ended. |
| 3 | Where was the message after the 4th receive? Which setting decided that? | The 4th receive returned `null` and the scratch DLQ showed 1 message. The queue's `maxReceiveCount: 3` (RedrivePolicy) decided it: after 3 receives without a delete, the next attempt moves the message to the DLQ. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | The move task finished `COMPLETED`, moved 1. The receive count went back to `"1"` (changed: a redriven message is a fresh delivery). The body and `correlation_id` `shrivatsa-d6-s01` were the same (did not change: the message attribute travelled with it). |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 4th send returned the same MessageId as the 1st (`9e872450-...`), so FIFO accepted it but stored nothing new. The queue held 3 messages, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | Receives returned A1, B1, then `None`. FIFO keeps order within a message group: A2 is held back until A1 is deleted, so while A1 is in flight nothing else from group A is delivered. B is a different group, so B1 was free to go. Order is only guaranteed within a group, not across groups. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | 30 s, which is what `day6/template.yaml` sets on the main queue (6 x the 5 s function timeout). If the timeout were only 5 s, a message still being processed (or retried, or delayed by a cold start or batch) could become visible again and be processed twice. 6x is the headroom AWS recommends for a Lambda consumer on SQS; I took the 6x figure from the template comment and AWS guidance, not from something I measured. |

## One sentence each

- At-least-once means: a message is delivered one or more times, never zero, so the consumer must cope with seeing the same message again (e.g. after a timeout, as with receive count 2 and 3 above).
- A DLQ is for: setting aside a message that keeps failing, after `maxReceiveCount` receives, so it stops blocking the queue and a person can look at it.
- A redrive is safe only after: the cause of the failure is fixed (and the consumer is idempotent), otherwise the message just fails again and returns to the DLQ.
