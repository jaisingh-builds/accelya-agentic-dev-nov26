# Day 9 prompts

Paste into your assistant (Devin or Copilot Chat) with the files named open. Read every line it gives you before you
keep it: `run_tests.py`, the alarms and the logs decide, not the assistant.

## Part 0 - Lab 1: what should wake someone up?

> Read `day8/template.yaml` (the three alarms, the queue's visibility timeout and redrive policy, the decider's timeout
> and `ReportBatchItemFailures`), `day8/model/MODEL_CARD.md` (cold start) and `day9/template.yaml` (the task-failed rule).
> For each alarm in `day9/design/m9-lab1.template.md`, give the metric, statistic, threshold, period, number of periods
> and missing-data treatment you would use, and the fact from those files that sets each number. Answer the four
> questions under the table with arithmetic from the templates. Don't pick for me which alarm to page on at night.

## Part A - Lab 2: the dashboard and the alarms

> 1. In `day9/template.yaml`, replace the TODO text widget in the dashboard body with five widgets, in data-flow order:
>    the container job (AWS/Events TriggeredRules of `accelya-m9-${LearnerId}-task-failed`); the events queue (oldest
>    message age and visible messages of `accelya-m8-${LearnerId}-refund-events.fifo`, and the DLQ
>    `accelya-m8-${LearnerId}-refund-events-dlq.fifo`); the decider (Errors, Throttles, p95 Duration of
>    `accelya-m8-${LearnerId}-refund-decider`); the model (namespace `Accelya/Refunds`, metric `recommendation_count`,
>    dimension `recommendation` = auto_approve, manual_review, reject_suggested, no_model; and AWS/SageMaker Invocations,
>    Invocation5XXErrors, ModelLatency of endpoint `accelya-m8-${LearnerId}-refund-risk`, variant AllTraffic); and one
>    `log` widget whose Logs Insights query reads `/aws/lambda/accelya-m4-${LearnerId}-processor`,
>    `/ecs/accelya-m5-${LearnerId}-enrich` and `/aws/lambda/accelya-m8-${LearnerId}-refund-decider` and shows every
>    WARNING and ERROR. The body stays one JSON document inside `!Sub |`: no comments, no trailing commas.
> 2. Add the four alarms the comment block names, with the thresholds from my `day9/design/m9-lab1-<id>.md`. Each one:
>    `AlarmName` exactly as named, an `AlarmDescription` that starts the runbook with "Runbook -", an explicit
>    `TreatMissingData`, `AlarmActions` and `OKActions` = the ops topic ARN given in the comment. Use metric math
>    (`Metrics` with `Expression`) for the ratio and for the sums (Errors + Throttles, and for the batch processor + AsyncEventsDropped), with `FILL(m, 0)` so a quiet minute is 0.
> Then run `python3 day9/tests/run_tests.py` and fix only what it names.

## Part B - Lab 3: the incident (evidence only)

> Paste the output of `alarms.py --history`, `ops_inbox.py` and `insights.py errors 30` / `insights.py by_message 30`.
> Don't ask the assistant to read the code or the configuration: the point is to diagnose from telemetry.

> Here is what my estate's telemetry shows since `<inject time>` (pasted below). Which component and which boundary
> (`source -> target`) is failing? Give the two or three readings that support it and one reading that would prove
> you wrong. Don't propose a fix yet.

## Part C - Lab 4: one IAM fix

> `day4/template.yaml`, `ProcessorRole`: replace the AWS-managed `AWSLambdaBasicExecutionRole` with a statement in the
> `zones` policy that allows only `logs:CreateLogStream` and `logs:PutLogEvents` on the processor's own log group
> (`!GetAtt ProcessorLogGroup.Arn`). The log group is created by the stack, so the function needs no
> `logs:CreateLogGroup`. Change nothing else.

## Part D - Lab 4: the cost checklist

> Here is the output of `day9/scripts/cost_check.py` (pasted). For each WATCH line and three CHECK lines, tell me what
> the setting costs per month at 2,000 cancellations a day and at zero traffic, using the AWS pricing page for us-east-1,
> and give me the page and the date you read it. If you can't read the page, say so: don't estimate.
