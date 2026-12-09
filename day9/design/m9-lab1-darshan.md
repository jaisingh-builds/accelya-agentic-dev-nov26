# Lab 1 · What should wake someone up? (HITL review)

Learner: `darshan`  ·  Assistant used: `Devin`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | `day8/template.yaml:260` redrive `maxReceiveCount` = 5 (deployed with the default): a message is in the DLQ only after 5 failed receives, so ONE message there is already a real failure that needs a person. Nothing reaches it by accident, so there is no "small" count to tolerate |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The decider drains at most 5 concurrent invocations × `BatchSize` 5 = 25 messages in flight (`day8/template.yaml:522-524`). A wave from `traffic.py` is 8 events. More than 50 waiting for 3 minutes running means the decider is not keeping up (down, throttled or failing), not a burst |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | `VisibilityTimeout` 180 s (`day8/template.yaml:255`, 6 × the 30 s function timeout). A healthy message is decided in seconds; an age over 300 s means it has already been received, failed and waited out one 180 s timeout at least once, so a PNR group is stuck |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings (metric math over `Accelya/Refunds` `recommendation_count`, Sum) | > 0.5 / 60 s / 5 of 5 | notBreaching (and `IF(total > 0, …, 0)` so a quiet minute is 0) | Cold start 5-8 s vs `ModelTimeoutMs` 2000 (deployed by `deploy_estate.sh`) and up to 5 concurrent calls (`ModelMaxConcurrency` 5 = the mapping's `MaximumConcurrency` 5): after a quiet spell one wave can fall back for up to its first minute or two. A broken endpoint is 100 % no_model on every minute. 5 consecutive minutes over 50 % pages within 5-6 minutes for a real fault, never for one cold wave |
| 5 | m9 container-task-failed (yours) | AWS/Events `TriggeredRules`, RuleName = `accelya-m9-<id>-task-failed`, Sum | > 0 / 60 s / 1 | notBreaching | The rule matches only an ECS task `STOPPED` with `exitCode` ≠ 0 (`day9/template.yaml:52-59`; enrich.py exits 2 config, 3 no input, 4 imbalance, 1 other). One match = one batch that never reached curated/, so the settlement data for that day is missing. The job runs once per file, so there is no noise to filter |
| 6 | m9 decider-errors (yours) | AWS/Lambda `Errors` + `Throttles` of `accelya-m8-<id>-refund-decider`, Sum (metric math, `FILL(m, 0)`) | > 0 / 60 s / 3 of 3 | notBreaching | With `ReportBatchItemFailures` a failed record is reported back, not raised, so `Errors` counts only invocation-level failures: a crash, an import error or the 30 s timeout (`day8/template.yaml:57`). A single throttle can be transient (5 concurrent is the cap); the same failure 3 minutes running is a broken deployment, and SQS keeps the messages meanwhile, so 3 minutes of waiting loses nothing |
| 7 | m9 batch-failures (yours) | AWS/Lambda `Errors` + `Throttles` + `AsyncEventsDropped` of `accelya-m4-<id>-processor`, Sum (metric math, `FILL(m, 0)`) | > 0 / 60 s / 1 | notBreaching | The processor is invoked asynchronously by S3: on error Lambda retries twice (`MaximumRetryAttempts: 2`, `day4/template.yaml:111`), then the event goes to the processor DLQ, and an event older than `MaximumEventAgeInSeconds` 3600 is dropped. Each count is a ticket file not processed, and a file is a whole night's settlement for an airline, so one is enough |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 × 180 s = **900 s, 15 minutes**, before the 5th failed receive lets it move to the DLQ. `oldest-message-age`
(> 300 s) fires first: after the second failure the message is already more than 300 s old, around minute 6, so
about **9 minutes before** `dlq-not-empty`. It is the early warning; `dlq-not-empty` is the confirmation.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

The wave of 8 is split over up to 5 concurrent decider invocations (`MaximumConcurrency` 5), so the first 5 calls hit
a cold endpoint at the same time. Each waits 1 s connect + 2 s read = 3 s, less than the 5-8 s cold start, so **all 5
fall back**. The remaining 3 are handled by invocations that already waited ~3 s each; if they call within the cold
window (5-8 s) they fall back too. So **5 to 8 of 8** can be no_model: 62 % to 100 % for that minute. A ratio
threshold alone can't tell that from an outage, so the alarm needs **5 consecutive one-minute periods** over 50 %. A
cold wave lasts one or two minutes and is over. A real fault (endpoint deleted, wrong model, permissions) is 100 % on
every minute that has traffic, so it alarms after 5 minutes, inside the 10-minute target. The `IF(total > 0 …)`
makes a quiet minute 0, so the alarm can't stay in ALARM just because nobody cancelled.

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**No.** A failure at 5g (emit) is caught inside the record handler and reported in `batchItemFailures`; the invocation
itself succeeds, so `Errors` doesn't move. The record goes back to the queue and is retried: first
**`oldest-message-age`** (> 300 s, after the second failed attempt) catches it, then **`dlq-not-empty`** after the 5th
attempt. The log line `event.retrying` / `event.dead_lettering` has the error_type and correlation_id to trace it.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

**`AsyncEventsDropped`** (AWS/Lambda, for `accelya-m4-<id>-processor`). If Lambda can't run the event (throttled past
the retry window, or older than `MaximumEventAgeInSeconds` 3600), it never reaches our code, so there is no log line.
With an on-failure destination configured (`day4/template.yaml:109`), the event record goes to the processor DLQ
`accelya-m4-<id>-processor-dlq`, where `queues.sh` shows it. That is why the batch alarm adds `AsyncEventsDropped` to
`Errors` and `Throttles`.

**One alarm I would NOT page on at night, and why:**
**`m8 queue-depth`.** By itself a deep queue only means "behind", and the decider catches up on its own once the cause
(a burst, a slow model) passes. SQS keeps every message for 4 days, and nothing is lost while it waits. If something is
actually wrong, `oldest-message-age`, `decider-errors` or `dlq-not-empty` fire as well, and those are the ones that
should wake someone. Queue depth goes to the ops inbox for the morning.
