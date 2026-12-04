# Lab 1 · What should wake someone up? (HITL review)

Learner: `dc`  ·  Assistant used: `Claude Code`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | A message reaches the DLQ only after `maxReceiveCount` 5 failed receives (`day8/template.yaml` RedrivePolicy). Each one is a cancellation with no decision, so one message is already an incident. An empty DLQ sends no data, so missing data counts as OK. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The decider can hold `BatchSize 5 x MaximumConcurrency 5 = 25` messages in flight. More than 50 visible means at least two full rounds are waiting, and 3 minutes rules out a short burst. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | `VisibilityTimeout 180` (6 x the 30 s timeout). A message older than 300 s has failed at least once and is waiting for its next try, so its FIFO group (one PNR) is blocked. |
| 4 | m9 inference-error-rate (yours) | `100 * FILL(no_model,0) / (FILL(auto_approve,0)+FILL(manual_review,0)+FILL(reject_suggested,0)+FILL(no_model,0))`, Sum per class (`Accelya/Refunds` `recommendation_count`, dimension `recommendation`) | > 20 % / 60 s / 3 of 5 datapoints | notBreaching | A no_model result is still a decision (MANUAL_REVIEW `R-NOMODEL`, MODEL_CARD), so one bad minute is a cost, not an outage. A cold-start wave fits in one or two minutes (see Row 4 below), so it can't make 3 breaching minutes. A real fault (endpoint down or wrong version) breaches every minute that has traffic and fires within 3-5 minutes. In a quiet minute the total is 0, so `x/0` gives no datapoint, which is missing data, which counts as not breaching. |
| 5 | m9 container-task-failed (yours) | AWS/Events `TriggeredRules`, `RuleName=accelya-m9-dc-task-failed`, Sum | >= 1 / 60 s / 1 | notBreaching | The rule matches only STOPPED with a non-zero exit code (2 config, 3 no input, 4 imbalance, 1 other: `enrich.py`). The job is a one-shot batch with no retry, so one failure means the day's enrichment didn't happen. The metric exists only when the rule matches, so missing data is the normal state. |
| 6 | m9 decider-errors (yours) | AWS/Lambda `Errors` + `Throttles` of `accelya-m8-dc-refund-decider`, Sum, `FILL(m,0)` | >= 1 / 60 s / 1 | notBreaching | With `ReportBatchItemFailures` and `raise_on_entire_batch_failure = False`, a failed record never fails the invocation. So `Errors` counts only a timeout (30 s), a crash or an init failure, and each of those is a code or config fault. `MaximumConcurrency 5` stays below any throttle limit, so one `Throttle` means a concurrency setting changed. |
| 7 | m9 batch-failures (yours) | AWS/Lambda `Errors` + `Throttles` + `AsyncEventsDropped` of `accelya-m4-dc-processor`, Sum, `FILL(m,0)` | >= 1 / 60 s / 1 | notBreaching | The processor is invoked asynchronously by S3 with `MaximumRetryAttempts 2`. One error is one of three attempts on a settlement file. A dropped event is a file nobody processed. Both are rare and both matter, so the threshold is 1. |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

> 5 x 180 s = **900 s = 15 min** (plus the processing time and about 1-2 min of SQS metric delay, so about 17-18 min, as the LABS say).
> **oldest-message-age fires first**: the age passes 300 s after the 2nd failed receive (2 x 180 s = 360 s > 300 s).
> With the 1-minute period and the metric delay, that's about 6-7 min. **dlq-not-empty** follows at about 15-18 min.
> queue-depth does not fire for one poisoned message, because there are far fewer than 50 visible.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

> One attempt costs at most 1 s connect + 2 s read = 3 s.
> The first 5 records (one per concurrent invocation, different PNRs) all start while the endpoint is cold, so **5 fall back**.
> The other 3 start about 3 s later, while the endpoint is still within its 5-8 s cold start, so **they can fall back too**.
> **Up to 8 of 8 (100 %)** fall back: 5 for certain, and the other 3 if the cold start runs past about 6 s.
> The whole wave finishes within about 6-9 s, so it lands in one 1-minute datapoint, or two if it straddles a minute
> boundary. The alarm needs **3 breaching datapoints out of 5**, so one wave can't page anyone.
> A real fault breaches every minute that has traffic, so it fires after 3 such minutes, well within 10.
> The catch: if traffic is too sparse to give 3 scored minutes in 5, the alarm stays quiet. The decisions are still
> safe (R-NOMODEL goes to manual review), and the dashboard's no_model line shows the trend.

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

> **No.** The record handler raises, `SqsFifoPartialProcessor` puts the record (and the rest of its PNR group) in
> `batchItemFailures`, and the invocation still **succeeds**, so `Errors` stays at 0.
> The message comes back after 180 s and is retried. **m8 oldest-message-age** catches it first (about 6-7 min).
> If it keeps failing, **m8 dlq-not-empty** catches it after 5 receives (about 15-18 min).
> The `event.retrying` / `event.dead_lettering` log lines (on the dashboard's WARNING/ERROR log widget) show it straight away.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

> **`AWS/Lambda AsyncEventsDropped`** of `accelya-m4-dc-processor` counts it. This covers retries exhausted
> (`MaximumRetryAttempts 2`), the event older than `MaximumEventAgeInSeconds 3600`, or throttled until it expired.
> The event is not lost. The function has a `DeadLetterQueue` (`given/day4/template.yaml`), so Lambda sends it to
> **`accelya-m4-dc-processor-dlq`** before it is dropped. A throttled event that never ran shows only in
> `Throttles` and `AsyncEventsDropped`, never in the logs. That's why batch-failures sums all three.

**One alarm I would NOT page on at night, and why:** `<dc: your call>`
