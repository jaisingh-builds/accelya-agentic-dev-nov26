# Lab 1 · What should wake someone up? (HITL review)

Learner: `shoaib`  ·  Assistant used: `Claude Code`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | A message reaches the DLQ only after `maxReceiveCount` 5 failed receives (`day8/template.yaml` redrive policy): it is a refund with no decision. There is no "normal" DLQ depth, so one message is enough. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The decider drains at most `MaximumConcurrency` 5 x `BatchSize` 5 = 25 records at a time. 50 visible for 3 minutes running is two full rounds that did not drain, so the decider is stopped or behind, not just busy. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | A poisoned message takes 5 x 180 s = 900 s to reach the DLQ (see below). At 300 s this alarm fires at about 6 minutes, about 9 minutes before the DLQ one, while the FIFO PNR group behind it is still blocked. |
| 4 | m9 inference-error-rate (yours) | metric math: `FILL(no_model,0) / (FILL(auto_approve,0)+FILL(manual_review,0)+FILL(reject_suggested,0)+FILL(no_model,0))` from `Accelya/Refunds` `recommendation_count`, Sum | > 0.5 / 60 s / 5 periods, **3 datapoints to alarm** | missing | One cold wave after a quiet spell can send all 8 scorings to no_model (see below), but it lasts under 10 s, so it fills only one 1-minute datapoint. 3 of 5 needs three bad minutes. A real fault (endpoint down, bad version) is 100 % no_model in every minute with traffic, so it fires after about 3-5 minutes, inside 10. `missing` (not notBreaching) keeps quiet minutes, where 0/0 gives no value, from clearing or diluting the count. |
| 5 | m9 container-task-failed (yours) | AWS/Events `TriggeredRules`, RuleName `accelya-m9-shoaib-task-failed`, Sum | >= 1 / 60 s / 1 | notBreaching | The rule matches only an m5 enrich task that STOPPED with a non-zero exit code (2 config, 3 no input, 4 imbalance, 1 other: `day9/template.yaml`). Each match is a whole batch run that did not produce output, never a transient blip. With no failures there is no datapoint, which is healthy. |
| 6 | m9 decider-errors (yours) | metric math: `FILL(Errors,0) + FILL(Throttles,0)` of `accelya-m8-shoaib-refund-decider`, Sum | > 0 / 60 s / 1 | notBreaching | With `ReportBatchItemFailures`, a failing record does not fail the invocation, so `Errors` counts only whole-invocation failures: init crash, out of memory, or the 30 s timeout. The time budget is 5 records x (1 s connect + 2 s model) = 15 s < 30 s (`ModelTimeoutMs` description), so a timeout means the budget is broken. Throttles should be 0 because concurrency is capped at 5. Either one means every record in the batch goes back to the queue. |
| 7 | m9 batch-failures (yours) | metric math: `FILL(Errors,0) + FILL(Throttles,0) + FILL(AsyncEventsDropped,0)` of `accelya-m4-shoaib-processor`, Sum | > 0 / 300 s / 1 | notBreaching | The processor is invoked asynchronously by S3 (`raw/` prefix), with `MaximumRetryAttempts` 2 and `MaximumEventAgeInSeconds` 3600 (`day4/template.yaml`). Every count is a raw file not validated. A 300 s period puts one file's three attempts in one datapoint, so one bad file pages once, not three times. |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 x 180 s = **900 s (15 min)** from the first receive to the DLQ. `oldest-message-age` (> 300 s) fires first: the message
is more than 300 s old after its second visibility timeout expires (2 x 180 = 360 s), so it fires at about 6 minutes.
`dlq-not-empty` fires at about 15 minutes. `queue-depth` may never fire, because one stuck message is far below 50.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

**Up to all 8.** The wave is split over up to 5 concurrent decider invocations (MaximumConcurrency 5, BatchSize 5).
Each scoring call costs at most 1 s connect + 2 s read = 3 s before it falls back. A cold start of 5-8 s outlasts 2-3
sequential calls in one invocation, so every record that reaches step 5e inside the cold window gets no_model. Only
records the rules would APPROVE are scored, so the count is "every scored record in the wave", and that can be all 8.

What stops it paging: the cold window is under 10 s, so it lands in **one** 1-minute datapoint (or two if it crosses a
minute boundary). The alarm needs **3 breaching datapoints out of 5**, with missing data treated as `missing`. A real
fault breaches every minute that has scored traffic, so 3 such minutes fire it within about 5 minutes (inside 10, as
long as scored traffic arrives in at least 3 of those minutes).

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**No.** `record_handler` logs `event.retrying` / `event.dead_lettering` at ERROR and re-raises. The batch processor
turns that into a `batchItemFailures` entry and the invocation still succeeds, so `Errors` stays 0. The record goes back
to the queue. `oldest-message-age` catches it first (about 6 min), then `dlq-not-empty` after the 5th receive (about 15 min).
The ERROR log lines (`event.retrying`) also show it on the dashboard's log widget.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

**`AsyncEventsDropped`** (AWS/Lambda, for `accelya-m4-shoaib-processor`). It counts events Lambda gave up on without
running the function successfully, e.g. throttled until `MaximumEventAgeInSeconds` 3600 ran out, or 1 + 2 retries
used up. The event goes to the processor's dead-letter queue (`DeadLetterQueue: SQS -> ProcessorDLQ` in
`day4/template.yaml`), so the S3 key can be found and replayed.

**One alarm I would NOT page on at night, and why:**

<!-- Your call (HITL): pick one of the seven and give the fact that makes it safe to wait until morning. -->
