# Lab 1 · Where should the model run? (HITL review)

Learner: `rohitb`  ·  Assistant used: `Claude Code`  ·  Prompt: `day8/prompts/m8-prompts.md` Part 0

Score each option 1-5 against the criterion, with the **fact** that justifies the score. Facts come from
`day8/model/MODEL_CARD.md`, `docs/REFERENCE_ARCHITECTURE.md` (hop 5) and the AWS documentation, not from memory.
Check every number the assistant gives you.

| # | Criterion | A. Inside the decider Lambda (model.json in the package): score + fact | B. SageMaker Serverless endpoint: score + fact |
|---|---|---|---|
| 1 | Latency per decision when warm, and the cold start | **5**. Logistic regression on 4 features (MODEL_CARD formula): a few multiplications and one `exp`, well under 1 ms in-process. Cold start adds only loading a 439-byte `model.json`, within the decider's own cold start. No network hop. | **3**. One InvokeEndpoint network round trip per APPROVE: measured 266-298 ms warm from my laptop in Lab 2 (less from inside the region). A serverless endpoint scales to zero, and its cold start measured 1997 ms (Lab 2 call 1). That is why the decider has a 1 s + 2 s budget and `invoke_model.py --warm` exists. |
| 2 | Model size and dependencies today, and if the next model needs scikit-learn or XGBoost | **2**. Today it is fine: plain JSON, no library (MODEL_CARD "no pickle, no library version to match"). But a Lambda .zip package is limited to 250 MB unzipped, including layers. numpy + scipy + scikit-learn (or XGBoost) next to Powertools gets close to or over that, which forces a container-image Lambda: a different build and deploy. | **5**. It already runs on the AWS scikit-learn serving image `1.2-1-cpu-py3` (template `RiskModel.Image`). scikit-learn is in the image. XGBoost has its own AWS serving image. The decider package does not grow. |
| 3 | Shipping a new model version without redeploying the decider (H5) | **1**. The model lives in the code package. Every new model is a new decider build, a new `code_version` and a new Lambda version, so model releases and code releases are coupled. | **4**. Publish `refund-risk-v2` once (immutable, `publish_model.py`), then deploy with `ModelVersion=refund-risk-v2`. The decider code and `code_version` are unchanged. Only the pinned `MODEL_VERSION` env var and the endpoint change. Not 5: the pin means the Lambda configuration is updated in the same deploy, on purpose (`version_mismatch` = R-NOMODEL). |
| 4 | Concurrency: 5 decider invocations at once (the event source mapping's MaximumConcurrency) | **5**. Each invocation scores in its own process. No extra limit, nothing to throttle. | **4**. Endpoint `MaxConcurrency: 5` = ESM `MaximumConcurrency: 5`. Each invocation processes its batch one record at a time, so at most 5 calls are in flight. More than that (e.g. someone else calling it) gives `throttled`, which becomes R-NOMODEL. It is sized exactly, with no headroom. |
| 5 | Cost at 2,000 cancellations a day (about 1,500 scored), and at zero traffic | **5**. No extra resource. Under 1 ms added to an invocation that runs anyway. Zero traffic costs zero. | **4**. Billed per ms of compute while serving, at the configured memory (2048 MB), plus data processed. About 1,500 calls a day × tens of ms each is cents a day (check the SageMaker pricing page for the current per-second rate). The decider is also billed while it waits on each call. Zero traffic costs zero (scales to zero), but the first call after idle pays a cold start. |
| 6 | What the decider does when the model is slow or missing | **3**. The model can't be slow or unreachable (no network). A broken `model.json` is a code bug: it raises, the record retries and then goes to the DLQ. There is no graceful "no model" path unless one is written. | **4**. Designed in (`scorer.py`): 1 s connect + `ModelTimeoutMs` read, **no retry**, and a `deadline` guard keeps 5 s to commit. Any failure (`timeout`, `not_ready`, `throttled`, `endpoint_error`, `bad_response`, `version_mismatch`) becomes MANUAL_REVIEW **R-NOMODEL**, logged `inference.failed` with an EMF `no_model` count. The refund is held for a human, never approved blind. |
| | **Total** | **21** | **24** |

**Choice:** `B` (SageMaker Serverless). *Proposed by the assistant for my review; the final choice is mine.*

**The one fact that decided it:** a new model version must ship on its own reviewed version (H5) without rebuilding
the decider. Inside the Lambda, every model change is a code release, and the next scikit-learn/XGBoost model would not
fit the 250 MB package limit anyway.

**When I would choose the other one:** if the model stays a tiny dependency-free formula like this one and latency or
cold starts matter more than an independent model release, for example spiky traffic with long idle gaps, where every
burst would wake a cold endpoint. A is also the cheaper and simpler choice when a model change is rare and a full decider
release (with its H5 decision-diff) is acceptable each time.

## The time budget (fill in the numbers)

A record that waits on the model holds its batch. Everything must finish inside the function timeout, and the function
timeout must stay well under the queue's visibility timeout, or a message is delivered twice while still being decided.

| Quantity | Value | Where it is set |
|---|---|---|
| Records per batch (BatchSize) | 5 | `day8/template.yaml` (`BatchSize: 5`, was 10 on Day 7) |
| Connect timeout + read timeout per model call | 1 s + 2000 ms = 3 s | `scorer.py` (`connect_timeout=1`), template parameter `ModelTimeoutMs` (default 2000) |
| Worst case: every record in the batch waits the full timeout | 5 × (1 s + 2 s) = **15 s** | my sum |
| Function timeout | 30 s | `Globals.Function.Timeout` |
| Visibility timeout (6 x the function timeout) | 180 s | `RefundEvents.VisibilityTimeout` |
| Endpoint cold start you measured in Lab 2 | **1997 ms** (call 1, 04-Dec). Warm: 298 ms, 266 ms (calls 2, 3) | `invoke_model.py`, call 1 |

The cold start (1997 ms) is right at the 2000 ms read timeout: a slightly slower cold start is a `timeout` and becomes
R-NOMODEL. That is why Lab 4 wakes the endpoint first (`invoke_model.py --warm`). `--leak` (a passenger name next to the
features) was refused: `ModelError`, never scored.

**Why no retry inside the model call, and what the decider does instead:** the budget allows ONE call per record
(15 s for a batch of 5 inside 30 s). A retry spends a record's share twice, and a few slow records would push the batch
past the function timeout: the whole batch comes back and FIFO holds every PNR group in it. Instead the decider takes
the safe answer at once: MANUAL_REVIEW `R-NOMODEL` (a human decides, nothing is approved blind). It is stored like any
decision, so a retry or replay returns the stored decision and does not ask the model again. It is visible as
`inference.failed` (WARNING, `error_code`) and as the EMF `recommendation_count` for `recommendation=no_model`.
