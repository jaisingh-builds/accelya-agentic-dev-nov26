# Lab 1 · Direct Consumer or Orchestrator? (HITL review)

Learner: `<id>`  ·  Assistant used: `<Devin / Copilot>`  ·  Prompt: `day7/prompts/m7-prompts.md` Part 0

Score each variant 1-5 against the criterion, with the **fact from the variant** that justifies the score.
Check every AWS claim the assistant made (docs, not memory). `docs/HITL_REVIEW_TEMPLATE.md` applies as on every day.

| # | Criterion | A. Direct Consumer: score + fact | B. Orchestrator: score + fact |
|---|---|---|---|
| 1 | Per-PNR order: does event 02 still wait for 01? | | |
| 2 | A failure in step 4: what happens to the message and to the rest of the PNR? | | |
| 3 | Cost per event at 50,000 cancellations a day (requests, transitions) | | |
| 4 | One event's logs: one place, one correlation_id? | | |
| 5 | Local tests without AWS | | |
| 6 | Module 8 adds a model call (5 s timeout): what changes? | | |

**Choice:** `<A or B>`

**The one fact that decided it:**

**What the assistant got wrong or left out (at least one):**

**When I would choose the other one:**
