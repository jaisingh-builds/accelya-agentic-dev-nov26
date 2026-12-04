# Lab 1 · What should wake someone up? (HITL review)

Learner: `<id>`  ·  Assistant used: `<Devin / Copilot>`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings | | | |
| 5 | m9 container-task-failed (yours) | TriggeredRules, Sum | | | |
| 6 | m9 decider-errors (yours) | Errors + Throttles, Sum | | | |
| 7 | m9 batch-failures (yours) | Errors + Throttles + AsyncEventsDropped, Sum | | | |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

**One alarm I would NOT page on at night, and why:**
