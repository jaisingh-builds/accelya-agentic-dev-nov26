# Day 7 prompts

Paste into your assistant (Devin or Copilot Chat) with the files named open. Read every line it gives you before you
keep it: the tests and the checkers decide, not the assistant.

## Part 0 - Lab 1: two processor patterns

> Read `docs/REFERENCE_ARCHITECTURE.md` (hop 5, steps 5a-5h, §5 and §10) and `day7/src/decider/handler.py` (docstring).
> Sketch two designs for the refund decider, each in under 40 lines of Python-like pseudocode plus a short list of the
> AWS resources it needs:
> A. **Direct Consumer**: one Lambda on the FIFO queue calls service modules in order (validate, idempotency, decide,
>    commit, emit).
> B. **Orchestrator**: the Lambda on the queue starts a Step Functions workflow per event; each step is a Lambda or a
>    direct service integration.
> For each, answer: how is per-PNR order kept? What happens to a message when step 4 fails? What does one event cost
> (requests, state transitions)? Where do the logs for one event live? How would you test it locally? What changes in
> Module 8 when a model call is added? Don't recommend one: I will choose.

## Part A - Lab 2: decide()

> Implement `decide()` in `day7/src/decider/decide.py`. The module docstring is the specification: follow its order
> exactly (first match wins). Read `day7/src/decider/ref/refund_rules.json` and `ref/policy.json` through the `ref`
> argument; don't open files. Money with `decimal.Decimal` only, `ROUND_HALF_UP` to 2 places, returned as a string;
> never `float`. Compare `(cancellation_timestamp, event_id)` tuples for staleness. Don't mutate the inputs, don't log,
> don't call AWS, don't read the clock. Then run `python3 day7/tests/run_tests.py` and fix only what the failing golden
> cases name; don't edit `day7/data/decide_cases.json`.

## Part B - Lab 3: the handler

> Implement `day7/src/decider/handler.py`. Its module docstring is the specification: steps 5a-5h, what to log and when.
> Use the provided modules as they are: `archive.py`, `contract.py`, `store.py`, `emit.py`, `ref_data.py`, `config.py`,
> `log.py`, and your `decide.py`. Use `SqsFifoPartialProcessor(skip_group_on_error=True)` with
> `raise_on_entire_batch_failure = False`. Build the clients at module level as named in the docstring (the tests
> replace `firehose`, `store` and `emitter`). Log only the keys in `docs/logging-contract.json` (v1.2); never an
> amount, a name or the body. Run `python3 day7/tests/run_tests.py` until it prints READY TO DEPLOY; don't edit the tests.

## Part C - Lab 4: the dead-letter trail query

> Write a CloudWatch Logs Insights query in `day7/queries/dead_letter_trail.query` that rebuilds the dead-letter trail
> for ONE correlation_id, written as the literal `{correlation_id}` (a script replaces it). It runs across two log
> groups. The decider logs one ERROR line per failed attempt: `message` is `event.retrying`, or `event.dead_lettering`
> on the last attempt. `dlq_watch.py` logs one INFO line, `message` = `dlq.observed`, when it first sees the message in
> the DLQ. Return all three kinds, oldest first: ts, message, correlation_id, message_id, event_id, attempt, error_type,
> error_code, boundary, service and code_version. Return nothing else: no @message, no payload fields. Then run
> `python3 day7/scripts/trail.py <correlation_id>` and fix the query until the trail meets the standard.
