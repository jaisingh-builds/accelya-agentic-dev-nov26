# Lab 1 · Where should the model run? (HITL review)

Learner: `gg8`  ·  Assistant used: `Claude Code`  ·  Prompt: `day8/prompts/m8-prompts.md` Part 0

Score each option 1-5 against the criterion, with the **fact** that justifies the score. Facts come from
`day8/model/MODEL_CARD.md`, `docs/REFERENCE_ARCHITECTURE.md` (hop 5) and the AWS documentation, not from memory.
Check every number the assistant gives you.

> DRAFT by the assistant. Repo facts are cited; AWS limits and prices marked *(AWS docs, verify)* are from memory
> and not checked against the documentation. The choice is the learner's: confirm or change it before committing.

| # | Criterion | A. Inside the decider Lambda (model.json in the package): score + fact | B. SageMaker Serverless endpoint: score + fact |
|---|---|---|---|
| 1 | Latency per decision when warm, and the cold start | **5** - 4 multiplications and an exp in-process: well under 1 ms. No extra cold start: model.json (439 bytes) loads with the function. | **3** - one network call per scored record. Lab 2 from a laptop: warm 297-343 ms, cold 2203 ms (call 1), inside the 2 s read budget only when warm: a cold call can end as `timeout` -> R-NOMODEL. Scales to zero when idle. |
| 2 | Model size and dependencies today, and if the next model needs scikit-learn or XGBoost | **2** - fine today (plain JSON). scikit-learn + numpy + scipy outgrow the 250 MB unzipped zip-package limit *(AWS docs, verify)*: then a container image or a layer, and the decider's cold start grows. | **5** - AWS scikit-learn serving image `1.2-1-cpu-py3` already (MODEL_CARD); XGBoost has its own image. The decider package never changes size. |
| 3 | Shipping a new model version without redeploying the decider (H5) | **1** - the model is in the package: every new version is a decider redeploy, mixing a model change with code changes. | **4** - new artefact `models/refund-risk/<version>/model.tar.gz`, new endpoint config. The decider pins `MODEL_VERSION` and rejects a different answer (`version_mismatch`), so the pin is changed with one parameter, not new code. |
| 4 | Concurrency: 5 decider invocations at once (the event source mapping's MaximumConcurrency) | **5** - scales with the decider itself: 5 invocations = 5 in-process models. | **4** - endpoint `MaxConcurrency 5` (MODEL_CARD, template `ModelMaxConcurrency`) matches the 5 invocations exactly; a 6th concurrent call is throttled -> `throttled` -> R-NOMODEL. |
| 5 | Cost at 2,000 cancellations a day (about 1,500 scored), and at zero traffic | **5** - a few ms more Lambda time per scored record: effectively free; zero at zero traffic. | **4** - serverless inference bills per ms of compute per GB memory plus data *(AWS docs, verify)*; ~1,500 short calls/day at 2048 MB is small. Zero at zero traffic (no provisioned concurrency). |
| 6 | What the decider does when the model is slow or missing | **3** - "slow" can't happen independently, but a bad model ships inside the decider: a model bug is a decider bug, no separate fallback path. | **5** - 1 s connect + 2 s read, no retry; any failure is `ModelUnavailable` -> MANUAL_REVIEW `R-NOMODEL`, logged `inference.failed` with `error_code` (hop 5, step 5e). Never approved blind. |
| | **Total** | **21 / 30** | **25 / 30** |

**Choice:** `B` *(assistant's draft score; the learner decides)*

**The one fact that decided it:** a new model version must ship (and be reviewed, H5) without redeploying the decider,
and the next model is likely to need scikit-learn or XGBoost, which do not fit comfortably in the Lambda package.

**When I would choose the other one:** when the model stays tiny and dependency-free (like today's 4 coefficients),
latency matters more than independent release, and the team accepts that a model change is a decider release.

## The time budget (fill in the numbers)

A record that waits on the model holds its batch. Everything must finish inside the function timeout, and the function
timeout must stay well under the queue's visibility timeout, or a message is delivered twice while still being decided.

| Quantity | Value | Where it is set |
|---|---|---|
| Records per batch (BatchSize) | 5 | `day8/template.yaml` (event source mapping) |
| Connect timeout + read timeout per model call | 1 s + 2000 ms = 3 s | `scorer.py`, template parameter `ModelTimeoutMs` |
| Worst case: every record in the batch waits the full timeout | 5 x (1 s + 2 s) = 15 s | your sum |
| Function timeout | 30 s | `Globals.Function.Timeout` |
| Visibility timeout (6 x the function timeout) | 180 s | `RefundEvents.VisibilityTimeout` |
| Endpoint cold start you measured in Lab 2 | 2203 ms (warm: 343 ms, 297 ms; from a laptop, so including the internet round trip) | `invoke_model.py`, call 1 |

**Why no retry inside the model call, and what the decider does instead:** a retry would double the worst case
(15 s -> 30 s, the whole function timeout) and could flip a decision between attempts. Instead one call, then
MANUAL_REVIEW `R-NOMODEL`: a human decides, nothing is approved blind, and the stored decision is replayed on
redelivery, never recomputed. If even a fallback can't be committed (under 5 s left), the record goes back to SQS
(`out_of_time`) and FIFO holds the rest of its PNR.
