# Day 9 review · can someone else run this estate at 3 a.m.?

Reviewer: `<you>`  ·  Author: `<neighbour>`  ·  Branch: `day9-<neighbour>`  ·  Commit reviewed: `<short sha>`

Score 1-5 with evidence (a file:line, an alarm name, a command output). "Looks fine" is not evidence.

| # | Check | Score | Evidence |
|---|---|---|---|
| 1 | `run_tests.py` on their template: dashboard 6/6, alarms 4/4 | | |
| 2 | The dashboard reads in data-flow order; each widget answers one question an on-call person would ask | | |
| 3 | Every alarm: a runbook line that says what to look at first; thresholds match their Lab 1 worksheet | | |
| 4 | Incident note written BEFORE the reveal; boundary named as `source -> target`; evidence from CloudWatch only | | |
| 5 | IAM: every finding has keep-or-fix with a reason; the fix is deployed and evidenced | | |
| 6 | Cost: every WATCH line decided, with a dated price or a measured value | | |
| 7 | Nothing left running: `cleanup_day9.sh` left-overs check empty (or why not) | | |

**One verdict** (hand over / hand over after fixes / don't hand over):

**The most important fix:**

**One thing they did better than you:**
