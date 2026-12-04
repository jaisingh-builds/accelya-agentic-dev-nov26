# Lab 1 · What should wake someone up? (HITL review)

Learner: `akhil`  ·  Assistant used: `Devin`  ·  Prompt: `day9/prompts/m9-prompts.md` Part 0

An alarm is a promise: when it fires, a person stops what they are doing. Too sensitive and people learn to ignore it;
too lax and the customer finds the problem first. Fill in every row with the **fact** behind the number (a log line,
a measured value from Days 4-8, a timeout in a template), not a feeling. Check every number the assistant gives you.

| # | Alarm | Metric and statistic | Threshold / period / periods | Missing data | The fact that sets the number |
|---|---|---|---|---|---|
| 1 | m8 dlq-not-empty (given) | SQS visible, Maximum | > 0 / 60 s / 1 | notBreaching | Redrive policy: maxReceiveCount=5 (day8/template.yaml) — a message only reaches the DLQ after 5 failed attempts. Arrival = human required, always. |
| 2 | m8 queue-depth (given) | SQS visible, Maximum | > 50 / 60 s / 3 | notBreaching | A traffic wave is ~8 events, BatchSize 5: one burst drains in seconds. >50 held for 3 min means the decider is down or far behind, not a burst. |
| 3 | m8 oldest-message-age (given) | SQS oldest age, Maximum | > 300 / 60 s / 1 | notBreaching | One retry cycle = 180 s visibility timeout. >300 s means a record has already failed twice — a stuck PNR group or a poison message, minutes before the DLQ. |
| 4 | m9 inference-error-rate (yours) | no_model / all scorings | > 0.8 / 60 s / 5 | notBreaching | Cold start 5–8 s vs ModelTimeoutMs 2000: after a quiet spell up to 5 concurrent cold calls time out — one wave can spike ~62% for 1–2 min. A real fault is ~100% sustained; 5 consecutive periods fires inside 10 min but never on one cold wave. |
| 5 | m9 container-task-failed (yours) | TriggeredRules, Sum | > 0 / 60 s / 1 | notBreaching | The TaskFailedRule only matches ECS STOPPED with exitCode != 0 (enrich.py exits 2/3/4/1 are all failures). One match = one failed job = a curated batch lost until retried. |
| 6 | m9 decider-errors (yours) | Errors + Throttles, Sum | > 0 / 60 s / 3 | notBreaching | Errors = invocation-level failure (timeout, crash, throttle) — infrastructure, not business. A single throttle can be transient; 3 consecutive minutes means it isn't. |
| 7 | m9 batch-failures (yours) | Errors + Throttles + AsyncEventsDropped, Sum | > 0 / 60 s / 1 | notBreaching | AsyncEventsDropped counts an S3 event that was never delivered after async retries: a ticket file silently never processed — zero log lines, only this metric sees it. |

**Row 3:** a poisoned message is retried until MaxReceiveCount (5) x the visibility timeout (180 s) before it reaches
the DLQ. How long is that, and which alarm fires first?

5 x 180 s = 900 s (15 min) to reach the DLQ. `oldest-message-age` (>300 s) fires first — about 10 minutes before
`dlq-not-empty` — and is the LEAD that lets you line the time up with the retry log lines.

**Row 4:** the endpoint's cold start is 5-8 s and the read timeout is 2 s (Day 8 Lab 2), and up to 5 decider
invocations call it at once. After a quiet spell, how many of one wave of 8 cancellations can fall back to no_model?
What in your alarm stops that one wave paging someone, while a real fault still fires within 10 minutes?

Up to 5 of 8 (~62%): 5 concurrent invocations hit a cold endpoint, all read-time-out at 2 s into a 5–8 s cold start;
the remaining 3 find it warm. The alarm's `> 0.8 for 5 consecutive 1-minute periods` sits above the ~62% one-wave
spike and outlasts the 1–2 min it covers — while a genuine outage (~100% no_model) still pages within 5 minutes.

**Row 6:** the decider reports per-record failures (`ReportBatchItemFailures`). Does a record that fails at 5g show up in
`Errors`? Then which alarm catches it?

No — a partial-batch response is a successful invocation, so a record failed at step 5g never increments `Errors`.
It is caught by `oldest-message-age` and `queue-depth` (the record keeps coming back), then `dlq-not-empty` after
maxReceiveCount=5.

**Row 7:** an S3 upload the processor never runs writes no log line at all. Which metric counts it, and where does the event go?

`AsyncEventsDropped` — the async invocation is dropped after its retries. The event goes nowhere (async Lambda has no
DLQ here); the file sits in `raw/` with no manifest, and only this metric knows it existed.

**One alarm I would NOT page on at night, and why:**

`queue-depth` (>50, 3 min). A backlog means the decider is slow or briefly stopped — but SQS retains events for 4 days,
FIFO order is preserved, and nothing is lost or wrong yet. It self-heals on restart and can be drained in the morning;
`oldest-message-age` and `dlq-not-empty` already page for the cases where a message is actually stuck or failed.
