# Day 7 review · the refund decider

Reviewer: `<you>`  ·  Author: `<neighbour>`  ·  Branch: `day7-<neighbour>`  ·  Commit reviewed: `<short sha>`

Score 1-5 with evidence (a file:line, a log line, a command output). "Looks fine" is not evidence.

| # | Check | Score | Evidence |
|---|---|---|---|
| 1 | `decide()` is pure: no clock, no AWS, no logging, inputs untouched; Decimal + ROUND_HALF_UP | | |
| 2 | Idempotency: a replay is skipped, an unemitted decision is re-emitted **as stored**, never recomputed | | |
| 3 | One transaction for the idempotency record and the ticket; a conflict goes back to 5b | | |
| 4 | Data errors decided (R-INVALID, quarantined); deployment / dependency errors raised and retried | | |
| 5 | **Logging contract v1.2: mandatory.** CONFORMANT, `code_version` on every line, no amounts, names or bodies | | |
| 6 | The dead-letter trail: their `trail.py` output meets the standard 7/7 | | |
| 7 | Lab 3 evidence: `check_decisions.py` 13/13; inbox holds 4 reviews with masked PNRs | | |

**One verdict** (ship / ship after fixes / don't ship):

**The most important fix:**

**One thing they did better than you:**
