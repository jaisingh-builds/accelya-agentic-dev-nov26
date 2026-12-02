# Day 8 review · the model in the decision

Reviewer: `<you>`  ·  Author: `<neighbour>`  ·  Branch: `day8-<neighbour>`  ·  Commit reviewed: `<short sha>`

Score 1-5 with evidence (a file:line, a log line, a command output). "Looks fine" is not evidence.

| # | Check | Score | Evidence |
|---|---|---|---|
| 1 | `risk.py` is pure: no clock, no AWS, no logging; exactly four features; bands compared as Decimal | | |
| 2 | Only an APPROVE calls the model; a replay, R-HIGHVALUE and the rules-only rejects never do | | |
| 3 | Nothing is approved blind: every failure path ends in MANUAL_REVIEW `R-NOMODEL`, never retried, never APPROVE | | |
| 4 | The model never refuses a refund: `reject_suggested` is `R-RISKHIGH` for a reviewer | | |
| 5 | **Logging contract v1.3: mandatory.** CONFORMANT; `model_version`, `recommendation`, `inference_ms` on every inference line; no features, no score, no amounts | | |
| 6 | EMF: the metric appears with no PutMetricData permission; dimensions are `recommendation` and `model_version` only | | |
| 7 | Lab 4 evidence: `check_decisions.py` 7/7; Lab 5 evidence: 5/5 with three `R-NOMODEL` | | |

**One verdict** (ship / ship after fixes / don't ship):

**The most important fix:**

**One thing they did better than you:**
