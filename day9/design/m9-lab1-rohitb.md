# Lab 1 · What should wake someone up? (HITL review)

Learner: `rohitb`  ·  Assistant used: `Claude Code (Opus 5.5)`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

Rows 4-7 are the assistant's proposal for my review; the numbers become mine once I have checked each fact.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | A message reaches `refund-events-dlq.fifo` only after `maxReceiveCount` 5 failed receives (`day8/template.yaml` RedrivePolicy). Nothing retries it after that: a refund nobody decided. The healthy depth is 0, so one message is already a fault. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The decider drains `BatchSize` 5 x `MaximumConcurrency` 5 = 25 records at a time, worst case 15 s a batch (5 x (1 s connect + 2000 ms read)), so about 100 a minute. At 2,000 cancellations a day (about 1.4 a minute) a healthy queue holds a handful. 50 visible for 3 minutes in a row means it is not draining. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | A healthy event is decided in its first batch (15 s worst case). A failed one comes back after `VisibilityTimeout` 180 s, and the retry runs at most 30 s (decider `Timeout`). 180 + 30 = 210 s < 300 s, so an event older than 300 s has failed at least twice. |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings: `Accelya/Refunds` `recommendation_count` Sum per `recommendation`, then `IF(total > 0, 100 * FILL(nm,0) / total, 0)`, with total = the four classes each wrapped in `FILL(m,0)` | >= 20 % / 60 s / 3 of 5 (`DatapointsToAlarm` 3, `EvaluationPeriods` 5) | notBreaching (the expression always returns a value, 0 when quiet) | **20 %:** warm calls took 244-298 ms against the 2000 ms read timeout (Day 8 Lab 2; again 257 and 244 ms on 04-Dec), so the warm no_model rate is 0. The endpoint has `MaxConcurrency` 5, so one of 5 slots failing = 1/5 = 20 %. **3 of 5 minutes:** measured on 04-Dec, one cold wave touches up to 2 minutes, and my first proposal, 2 of 3, paged on it (question below). **The `IF` guard:** a GetMetricData test on 04-Dec returned no datapoint at all for a plain `0/0` on a quiet minute; the `IF` form returns 0. |
| 5 | m9 container-task-failed (yours) | `AWS/Events` `TriggeredRules`, `RuleName` = `accelya-m9-<id>-task-failed`, Sum | > 0 / 60 s / 1 | notBreaching (the metric has data only when the rule matches) | `TaskFailedRule` matches only STOPPED with a non-zero exit code (`enrich.py`: 2 config, 3 no input, 4 imbalance, 1 other). A good run never matches. Nothing in `day5/template.yaml` restarts a stopped task. One match = one settlement date not enriched until a person runs it again. |
| 6 | m9 decider-errors (yours) | `AWS/Lambda` `Errors` + `Throttles` of `accelya-m8-<id>-refund-decider`, Sum, as `FILL(e,0) + FILL(t,0)` | > 0 / 60 s / 1 | notBreaching | Worst-case batch 15 s < `Timeout` 30 s: a healthy decider never times out. The event source mapping's `MaximumConcurrency` 5 means it never throttles itself. Per-record failures don't count (`ReportBatchItemFailures`). So any Error is a whole batch (up to 5 refunds) crashing, timing out or running out of memory. |
| 7 | m9 batch-failures (yours) | `AWS/Lambda` `Errors` + `Throttles` + `AsyncEventsDropped` of `accelya-m4-<id>-processor`, Sum, as `FILL(e,0) + FILL(t,0) + FILL(d,0)` | > 0 / 60 s / 1 | notBreaching | The processor runs once per uploaded file. A healthy run has no Error, and a repeat file is a logged no-op (`traffic.py`). A failed file is retried twice (`MaximumRetryAttempts` 2, about 1 and then 2 minutes later), then goes to `accelya-m4-<id>-processor-dlq`. One file is a whole business date of ticket issues, so the first Error is worth a look. |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 x 180 s = 900 s = **15 minutes** from the first receive until it moves to the DLQ, plus a few seconds of polling.
**oldest-message-age fires first:** the event passes 300 s while it is still being retried, so the alarm fires on the
next 1-minute point, about **5-6 minutes** in. dlq-not-empty follows at about **15-16 minutes**.
queue-depth doesn't fire at all: one poisoned message among waves of 8 never makes 50 visible.
One AWS caveat (SQS metric documentation, not the template): after a message has been received 3 times,
`ApproximateAgeOfOldestMessage` points at the next-oldest message instead. That happens at 360 s, after the 300 s
threshold was already crossed. In a FIFO queue, the messages behind it in the same message group keep the age rising anyway.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

**All 8 are scored.** `traffic.py` sends fresh tickets 10 days before departure, so each one is an APPROVE, and
`should_score` sends only APPROVE to the model. Each invocation scores its records one after another, and every call
gives up after 2 s. With a cold start of up to 8 s, any call that starts in the first 6 s gets no answer in time. That
means the calls at 0, 2 and 4 s, and the one at 6 s, which would need an answer by 8 s. 8 records spread over up to 5
concurrent invocations is at most 2 calls each, all started within about 4 s. So **up to all 8 (worst case 7-8 of 8)
fall back to no_model**: that minute's rate is near 100 %, far above any threshold.
**Measured on 04-Dec (run `rohitb-d9-001`, endpoint idle since the deploy):**
- All 8 fell back as `inference.failed`: 5 timed out (`ReadTimeoutError`, `error_code=timeout`) and 3 were refused
  by the cold endpoint (`ClientError`, `error_code=throttled`).
- The calls ran from about 07:09:59.7 to 07:10:05.4, about 6 s, as predicted. The EMF timestamp is taken when the
  call starts. The wave crossed the 07:10:00 boundary: 1 no_model in minute 07:09 and 7 in minute 07:10, both 100 %.
  So the "about 13 %" split case happened on the first try.
- My first proposal was 2 of 3 minutes. It went **ALARM at 07:11:10 and OK at 07:13:10**, so this one wave paged.
- `invoke_model.py` at 07:16:39 confirmed the endpoint was healthy. Call 1 took 2193 ms (cold again after 6 idle
  minutes, over the 2000 ms read timeout). Calls 2 and 3 took 257 and 244 ms.

**What stops it:** time, not the threshold. A wave's scoring calls last seconds (about 6 s measured, 8 s worst
case), so it touches at most **2** 1-minute points. The alarm needs **3 of 5** points at or above 20 %, so one wave can never fire it. After the
cold start the endpoint is warm and the next wave scores normally. A real fault fails every wave: with traffic in 3 of
any 5 minutes the alarm fires in 3-5 minutes, inside the 10-minute target.
**Limits I accept:**
- Lab 3's 3 waves, 45 s apart, span about 105 s with send time. They touch 3 minutes most of the time, but only 2 if
  the first wave starts in the first 15 s of a minute. Then this alarm stays quiet, and the fault shows first in the
  model widget (no_model) and in the `inference.failed` WARNING lines of the log widget.
- At 2,000 cancellations a day (about 1.4 a minute), some minutes have no scoring at all. 3 of 5, not 3 of 3, so
  that two quiet minutes don't hide a real fault.
- `invoke_model.py --warm` before a planned wave avoids the cold fallbacks altogether.

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**No.** The handler returns that record in `batchItemFailures` and the invocation ends normally, so `Errors` stays 0
and decider-errors doesn't fire. SQS makes the record visible again after 180 s, and after 5 receives (900 s) it goes
to the DLQ. **oldest-message-age** (row 3) catches it first, at about 5-6 minutes, and **dlq-not-empty** (row 1)
confirms it at about 15 minutes. Before either alarm, the retry shows in the decider log at WARNING or ERROR, and the
dashboard's log widget lists it.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

Two `AWS/Lambda` metrics of the processor count it:
- **`Throttles`** counts it straight away, if Lambda could not run it.
- **`AsyncEventsDropped`** counts it when Lambda gives up. For a throttled event that is after
  `MaximumEventAgeInSeconds` 3600 s. For a failing one it is after `MaximumRetryAttempts` 2.

Lambda then sends the event to the processor's `DeadLetterQueue`, **`accelya-m4-<id>-processor-dlq`**, with the S3
object key in the message. That is why batch-failures adds both metrics to `Errors`: an Error-only alarm never sees
an upload that never ran.

**One alarm I would NOT page on at night, and why:**

_To be decided by me (rohitb). Prompt Part 0 says the assistant doesn't pick. Facts to weigh:_
- _container-task-failed: the enrich job runs per settlement date. A failed task waits safely until the morning
  unless settlement is due overnight. Its event also lands in the ops inbox on its own, through `TaskFailedRule`._
- _batch-failures: a failed file is retried twice, then kept in the processor DLQ, not lost._
- _inference-error-rate: a no_model refund is held as MANUAL_REVIEW (R-NOMODEL), not paid wrongly. Customers wait,
  but no money moves._
- _decider-errors / dlq-not-empty: refunds stop being decided at all. These are the strongest case for a night page._
