# Lab 1 · Where should the model run? (HITL review)

Learner: `<id>`  ·  Assistant used: `<Devin / Copilot>`  ·  Prompt: `day8/prompts/m8-prompts.md` Part 0

Score each option 1-5 against the criterion, with the **fact** that justifies the score. Facts come from
`day8/model/MODEL_CARD.md`, `docs/REFERENCE_ARCHITECTURE.md` (hop 5) and the AWS documentation, not from memory.
Check every number the assistant gives you.

| # | Criterion | A. Inside the decider Lambda (model.json in the package): score + fact | B. SageMaker Serverless endpoint: score + fact |
|---|---|---|---|
| 1 | Latency per decision when warm, and the cold start | | |
| 2 | Model size and dependencies today, and if the next model needs scikit-learn or XGBoost | | |
| 3 | Shipping a new model version without redeploying the decider (H5) | | |
| 4 | Concurrency: 5 decider invocations at once (the event source mapping's MaximumConcurrency) | | |
| 5 | Cost at 2,000 cancellations a day (about 1,500 scored), and at zero traffic | | |
| 6 | What the decider does when the model is slow or missing | | |

**Choice:** `<A or B>`

**The one fact that decided it:**

**When I would choose the other one:**

## The time budget (fill in the numbers)

A record that waits on the model holds its batch. Everything must finish inside the function timeout, and the function
timeout must stay well under the queue's visibility timeout, or a message is delivered twice while still being decided.

| Quantity | Value | Where it is set |
|---|---|---|
| Records per batch (BatchSize) | | `day8/template.yaml` |
| Connect timeout + read timeout per model call | 1 s + `<ModelTimeoutMs>` | `scorer.py`, template parameter |
| Worst case: every record in the batch waits the full timeout | `<batch x (1 s + read)>` | your sum |
| Function timeout | | `Globals.Function.Timeout` |
| Visibility timeout (6 x the function timeout) | | `RefundEvents.VisibilityTimeout` |
| Endpoint cold start you measured in Lab 2 | | `invoke_model.py`, call 1 |

**Why no retry inside the model call, and what the decider does instead:**
