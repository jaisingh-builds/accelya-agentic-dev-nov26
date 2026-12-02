# Day 8 prompts

Paste into your assistant (Devin or Copilot Chat) with the files named open. Read every line it gives you before you
keep it: the tests and the checkers decide, not the assistant.

## Part 0 - Lab 1: where should the model run?

> Read `day8/model/MODEL_CARD.md`, `day8/model/code/inference.py` and `docs/REFERENCE_ARCHITECTURE.md` (hop 5 and step 5e).
> Compare two ways to host the refund-risk model for the refund decider:
> A. **Inside the decider Lambda**: `model.json` packaged with the function, scored in-process.
> B. **SageMaker Serverless Inference**: an endpoint the decider calls with InvokeEndpoint.
> For each, answer with numbers where you can, and say where each number comes from: latency when warm and on a cold
> start; what happens when the next model needs scikit-learn or XGBoost (package size limits); how a new model version
> ships, and whether the decider must be redeployed; concurrency with 5 decider invocations at once; cost at 2,000
> cancellations a day and at zero traffic; what the decider should do when the model is slow or missing. Don't
> recommend one: I will choose.

## Part A - Lab 3: risk.py

> Implement `day8/src/decider/risk.py`. The module docstring is the specification: four functions, `should_score`,
> `features`, `recommend` and `apply`. Read thresholds, bands and fare families through the `ref` argument
> (`ref.policy`, `ref.rules`); don't open files. Use `decimal.Decimal` for the ratio and for comparing a score with a
> band, `math.log1p` for the hours, and `datetime` in UTC for the dates. Return exactly the four feature keys, the two
> family flags as `int`. Don't mutate the inputs, don't log, don't call AWS, don't read the clock. Then run
> `python3 day8/tests/run_tests.py` and fix only what the failing golden cases name; don't edit `day8/data/risk_cases.json`.

## Part B - Lab 4: step 5e in the decider, and the metric

> 1. Implement `metric_fields()` in `day8/src/decider/emf.py`. Its docstring is the specification, including the exact
>    `_aws` block. Read `docs/logging-contract.json` (v1.3, the `emf` section): only these metric names, units and
>    dimension keys are allowed.
> 2. Implement `assess()` in `day8/src/decider/handler.py`. The module docstring, step 5e, is the specification. Use
>    `risk`, `scorer.score()`, `emitter.inference()`, `emf.metric_fields()` and `CFG` as they are; catch only
>    `ModelUnavailable`. Log `inference.scored` (INFO) or `inference.failed` (WARNING, with `error_type` and
>    `error_code`), each with the metric fields and the `keys` you are given. Never log the features, the score or an
>    amount. Don't change anything outside `assess()`.
> Run `python3 day8/tests/run_tests.py` until it prints READY TO DEPLOY; don't edit the tests.
