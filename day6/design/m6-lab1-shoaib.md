# M6 Lab 1 - SQS by hand (shoaib)

Fill each answer from what your terminal printed, not from the slides.

| # | Question | What you saw |
|---|----------|--------------|
| 1 | Second receive straight after the first: what came back, and why? | **Nothing (`null`).** The 1st receive returned `{"event_id":"evt-SCRTCH-01"}` with count 1; the 2nd, right after, returned `null`. The message is not gone: it is in flight (invisible) for the queue's 10 s visibility timeout, so no other consumer can take it. |
| 2 | ApproximateReceiveCount on the 2nd and 3rd receive | **`2`, then `3`** (each after the 10 s timeout ran out without a delete, so the same message became visible again and its count went up by one). |
| 3 | Where was the message after the 4th receive? Which setting decided that? | **In the scratch DLQ.** The 4th receive returned `None`, and `ApproximateNumberOfMessages` on the DLQ was **1**. The queue's redrive policy, **`maxReceiveCount = 3`**, decided it: after 3 receives that were never deleted, SQS moves the message to the DLQ. |
| 4 | After the redrive: receive count, correlation_id - what changed, what didn't? | The move task finished `COMPLETED`, `moved: 1`. On receive: **count reset to `1`**, body unchanged (`{"event_id":"evt-SCRTCH-01"}`) and **`correlation_id` unchanged (`shoaib-d6-s01`)**. Changed: the receive count (it starts again). Not changed: body and message attributes, so the correlation id still links the logs. |
| 5 | FIFO: what did the 4th send (same deduplication id) return? How many messages on the queue? | The 4th send (group A, dedup `a1`) returned the **same MessageId and SequenceNumber as the 1st** (`a9ec5f7a-eac3-449a-923f-3a9b3ce3d703`, `18906568023718895616`): SQS accepted it but dropped the duplicate. The queue held **3** messages, not 4. |
| 6 | FIFO: the three receives returned A1, B1, None. Why not A2 before B1? | FIFO orders only **within a message group**. A2 is in group A behind A1, and A1 had been received but not deleted, so group A was blocked until A1 is deleted or becomes visible again. Group B is independent, so B1 was delivered meanwhile. The 3rd receive returned `None` because A2 was still held behind A1. |
| 7 | Your consumer takes up to 5 s. What visibility timeout would you set, and why 6x? | **30 s (6 x 5 s).** The timeout must be longer than the consumer needs, or the message reappears while it is still being worked on and gets processed twice. AWS recommends at least 6 times the function timeout for a Lambda consumer, to leave room for retries, throttling and batch processing. (Reasoned, not observed: it was not a terminal step.) The Day 1 template used the same rule (180 s for a 30 s function). |

## One sentence each

- At-least-once means: a message may be delivered **more than once** (for example when the visibility timeout expires before a delete), so the consumer must handle duplicates and be idempotent.
- A DLQ is for: holding messages that **could not be processed after `maxReceiveCount` attempts**, so a person can inspect them instead of retrying forever or losing them.
- A redrive is safe only after: the **root cause is fixed** (otherwise the message fails again and returns to the DLQ), and the consumer can cope with an old message arriving out of order.
