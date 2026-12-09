# Lab 1 · What should wake someone up? (HITL review)

Learner: `chandra`  ·  Assistant used: `Devin`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | A message only reaches the DLQ after `MaxReceiveCount` 5 failed attempts (`day8/template.yaml:22-25, 260`). It is a refund nobody has decided, so **one** is enough to page. Quiet = no datapoint = healthy. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The decider drains at most `MaximumConcurrency 5 × BatchSize 5` = 25 records per round (`day8/template.yaml:522-524`). More than 50 for 3 minutes means at least two rounds behind *and* not catching up. One burst (e.g. the 8-event wave × a few) won't hold for 3 periods. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | A healthy message is gone in seconds: one decider run takes up to 30 s (`Timeout: 30`, l.57). 300 s is well past one visibility cycle (180 s, l.255) and 10× the function timeout, so a message stuck for 5 min is being retried, not just waiting. |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings: `IF(total>0, FILL(no_model,0)/total, 0)` over `Accelya/Refunds recommendation_count` (Sum, the four `recommendation` values) | > 0.5 / 60 s / **3 of 5** (`DatapointsToAlarm 3`, `EvaluationPeriods 5`) | notBreaching (and FILL→0: a quiet minute is 0, not missing) | A cold endpoint takes 5-8 s, longer than `ModelTimeoutMs 2000` (`day8/template.yaml:33-38`), so the first calls after a quiet spell fall back to `no_model`. One wave lasts under a minute = **one** breaching datapoint. A real fault (endpoint down, a 1 ms timeout) breaches every minute there is traffic: 3 of 5 minutes → alarm in about 3 min, well within 10. |
| 5 | m9 container-task-failed (yours) | `AWS/Events TriggeredRules`, `RuleName=accelya-m9-<id>-task-failed`, Sum | > 0 / 60 s / 1 | notBreaching | The rule only matches `STOPPED` with `exitCode` anything-but 0 (`day9/template.yaml`, `TaskFailedRule`). enrich.py exits 2 config / 3 no input / 4 imbalance / 1 other, and the job runs once a night with no automatic retry, so **one** failed task = no curated data for settlement. |
| 6 | m9 decider-errors (yours) | `FILL(Errors,0) + FILL(Throttles,0)` of `accelya-m8-<id>-refund-decider`, Sum | > 0 / 60 s / 1 | notBreaching | With `ReportBatchItemFailures` (l.523) a bad *record* is returned in `batchItemFailures` and the invocation **succeeds**, so `Errors` counts only whole-invocation failures: the archive failing (5a raises), a 30 s timeout, an init crash. None of those is normal. Throttles shouldn't happen either: the ESM caps concurrency at 5 (l.524). So any non-zero minute is a fault. |
| 7 | m9 batch-failures (yours) | `FILL(Errors,0) + FILL(Throttles,0) + FILL(AsyncEventsDropped,0)` of `accelya-m4-<id>-processor`, Sum | > 0 / 60 s / 1 | notBreaching | Each S3 upload is one async invoke, retried `MaximumRetryAttempts 2` with `MaximumEventAgeInSeconds 3600` (`day4/template.yaml:111-112`), then sent to `ProcessorDLQ`. One dropped event = one settlement file never processed, and there is no other signal (see row 7 below). |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 × 180 s = **900 s = 15 min** (plus the delay until the decider first receives the message, and the DLQ metric's own
1-2 min lag: the lab measures about 18 min). **oldest-message-age fires first**: the message is at least 180 s old at
the second receive, crosses 300 s during the second visibility window, and SQS metrics arrive a few minutes late. So
it pages at about 5-7 min, roughly 10 minutes before dlq-not-empty confirms it at about 15-18 min.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

- The 8 events (one per PNR, so 8 message groups) spread over up to **5 concurrent invocations**. Each call is 1 s
  connect + 2 s read = about 3 s per timed-out call.
- Round 1: 5 calls in parallel all time out by about 3 s. Round 2: the remaining 3 records are called at about 3-6 s,
  still inside an 8 s cold start, so they time out too.
- **Worst case: all 8 of 8 fall back to no_model**, rate 1.0. Best case (5 s cold start), the round-2 calls succeed:
  5 of 8, rate 0.63.
- **Either way, one wave is above the 0.5 threshold.** What stops the page is `DatapointsToAlarm 3` of
  `EvaluationPeriods 5` on 60 s periods. The wave lasts seconds, so it breaches **one** minute. The next minutes are
  0 (`FILL`/`IF(total>0, …, 0)`, not missing) or fully warm.
- A real fault breaches every minute with traffic. 3 breaching minutes out of 5 → ALARM in about 3 min, under the
  10-minute bound. The lab's incident traffic (3 waves, 45 s apart) covers 3 minutes, so it is enough.

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**No.** A failure at 5g (emit to Firehose/SNS) raises inside the record handler. `SqsFifoPartialProcessor` catches
it and returns the record, plus the rest of its PNR group, in `batchItemFailures`. The invocation returns normally,
so `Errors` stays 0. The record goes back to the queue and retries every 180 s. **oldest-message-age** catches it
first (> 300 s, about 5-7 min), **queue-depth** too if many PNRs are affected. After 5 attempts, **dlq-not-empty**
confirms it. In the logs: `event.retrying` ERROR lines with `error_type`, then `event.dead_lettering`.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

**`AsyncEventsDropped`**. AWS docs: *"the number of events that are dropped without successfully executing the
Event Function. If you configure a dead-letter queue … events are sent there before they're dropped."* Typical
causes: the function is throttled (e.g. reserved concurrency 0, which AWS documents as sending new events straight
to the DLQ *without retries*), or it errors on every try and exhausts `MaximumRetryAttempts 2` /
`MaximumEventAgeInSeconds 3600`. `Throttles` / `Errors` rise along the way. The event goes to **`ProcessorDLQ`**
(`DeadLetterQueue: Type SQS`, `day4/template.yaml:107-109`), holding the S3 event with the object key and no body
processed. The function's log group shows nothing, which is why the alarm adds this metric to Errors + Throttles.

**One alarm I would NOT page on at night, and why:** **m8 queue-depth (> 50 for 3 min).** At 2,000 cancellations a
day (about 1.4/min), 50 visible messages can only build up if the decider has stopped draining. That is exactly when
**oldest-message-age** has already paged (a stuck message is > 300 s old long before 50 pile up), and **decider-errors**
pages too if the cause is invocation-level. At night queue-depth would only send a second page for the same incident.
I'd route it to a ticket / business-hours channel and keep it on the dashboard. The day-time exception is a traffic
spike (e.g. a mass schedule change), where depth shows load rather than a fault, which is a capacity decision, not a
3 a.m. one.

Numbers checked against: `day8/template.yaml` (l.22-38, 57, 255-260, 331-373, 522-524), `day4/template.yaml`
(l.99-112), `day9/template.yaml` (`TaskFailedRule`), AWS Lambda docs "Types of metrics for Lambda" (AsyncEventsDropped)
and "Capturing records of Lambda asynchronous invocations" (reserved concurrency 0 → DLQ without retries).
