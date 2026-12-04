# Lab 1 · What should wake someone up? (HITL review)

Learner: `suhita`  ·  Assistant used: `Claude Code`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | A message reaches the DLQ only after `maxReceiveCount` 5 failed attempts (day8/template.yaml line 260), so a single message is already a record that failed five times. Nothing should ever sit there: zero tolerance, one period. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | The consumer takes 5 per batch with `MaximumConcurrency` 5 (line 522-524), so 25 records are in flight per cycle; peak input is 50/min (reference architecture). More than 50 visible for 3 minutes means the consumer is behind, not that a burst is passing. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | The visibility timeout is 180 s (line 255, 6 x the 30 s function timeout). One failed attempt keeps a record away for 180 s, so 300 s means it has failed at least twice, or is stuck behind a failing record of its own PNR group (FIFO). |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings, metric math over `recommendation_count` with `FILL(m, 0)` | > 0.5 / 300 s / 2 of 2 | notBreaching | Cold start 5-8 s against a 2 s read timeout means one quiet-spell wave falls back to `no_model` by design (see question). The endpoint is warm after that wave, so a wave breaches ONE 5-minute period; a real fault (endpoint down, wrong model version) breaches both, and 2 x 300 s fires inside 10 minutes. |
| 5 | m9 container-task-failed (yours) | `AWS/Events` TriggeredRules of `accelya-m9-<id>-task-failed`, Sum | >= 1 / 60 s / 1 | notBreaching | The rule matches only an enrich task that STOPPED with a non-zero exit code (day9/template.yaml): 2 config, 3 no input, 4 imbalance, 1 other. Each of those is a real failure of a job that runs once, so one is enough. |
| 6 | m9 decider-errors (yours) | `Errors` + `Throttles`, Sum, metric math with `FILL(m, 0)` | >= 1 / 300 s / 1 | notBreaching | With `ReportBatchItemFailures` a bad record does NOT count as an error (see question), so `Errors` only counts a whole invocation failing: the archive step (5a) raising, the 30 s timeout, or a crash. Those return the whole batch to SQS. Throttles are added because the mapping caps at 5 concurrent. |
| 7 | m9 batch-failures (yours) | `Errors` + `Throttles` + `AsyncEventsDropped` of the processor, Sum, with `FILL(m, 0)` | >= 1 / 300 s / 1 | notBreaching | The processor runs on S3 events (async invoke) with `MaximumRetryAttempts` 2 and a 60 s timeout (day4/template.yaml lines 99 and 111). After the retries the event is dropped, and no destination is configured to keep it. `AsyncEventsDropped` is the only trace. |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 x 180 s = **900 s = 15 minutes** of attempts before the move. The alarms fire in this order: oldest-message-age
(> 300 s) first, a few minutes in (5 minutes of age, plus SQS metrics arriving about a minute late), then dlq-not-empty
at about 15 minutes, once the message has moved. queue-depth never fires for one poisoned message: it is not "visible"
while its visibility timeout runs, and one message is far below 50. (Lab 3 says the same in practice: slow faults alarm
at about 7 minutes and reach the DLQ at about 18.)

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

A batch is handled one record at a time, and each model call gives up after 2 s. Calls made at t = 0, 2 and 4 s land
inside the cold start (5-8 s) and certainly time out; the call at t = 6 s also times out when the cold start is 7-8 s.
So **3 or 4 of every batch of 5** fall back. A wave of 8 cancellations arrives as two batches handled at the same
time (5 + 3, or one per PNR group), so **between 6 and all 8** can fall back; every one of them that would have been an
APPROVE becomes `R-NOMODEL`. What keeps that from paging: the alarm needs a ratio above 50% in **both** of two
consecutive 5-minute periods. The first wave warms the endpoint, so the next period is clean. A real fault stays
broken through both periods and fires in at most 10 minutes. (`FILL(m, 0)` stops a quiet period dividing zero by zero,
and `notBreaching` keeps zero traffic from being an alarm.)

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**No.** The processor catches the exception, returns that record in `batchItemFailures`, and the invocation itself
succeeds, so `Errors` stays 0. The record is retried by SQS instead. The alarms that catch it are the queue ones:
**oldest-message-age** first (the record keeps failing and ageing), then **dlq-not-empty** once it has failed five
times. This is why `decider-errors` alone is not enough, and why the three given m8 alarms matter.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

`AWS/Lambda` **`AsyncEventsDropped`**, counted against the processor. The event goes **nowhere**: day4/template.yaml
sets `MaximumRetryAttempts: 2` and no failure destination or DLQ, so after the retries Lambda discards the event. The
file stays in S3 unprocessed and nothing else records that it was missed, so this metric is the only signal.

**One alarm I would NOT page on at night, and why:** _(your decision, per the prompt: write it yourself)_

Things to weigh, from the facts above, when you choose:
- **queue-depth** and **oldest-message-age** are early warnings for the same fault the DLQ alarm confirms later, so one
  of them can wait until morning while dlq-not-empty pages.
- **inference-error-rate** can be a cold start or a model deployment, and the fallback holds refunds for a reviewer
  instead of paying them blind, so nothing is lost overnight.
- **batch-failures** and **container-task-failed** hold work that has no deadline until the next business day, but a
  dropped S3 event is invisible anywhere else.
