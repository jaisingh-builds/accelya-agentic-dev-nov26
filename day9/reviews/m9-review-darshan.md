# Day 9 review · can someone else run this estate at 3 a.m.?

Reviewer: `darshan` (AI-assisted with Devin, checked by me)  ·  Author: `akhil`  ·  Branch: `day9-akhil`  ·
Commit reviewed: `3ce56cf`

Score 1-5 with evidence (a file:line, an alarm name, a command output). "Looks fine" is not evidence.

| # | Check | Score | Evidence |
|---|---|---|---|
| 1 | `run_tests.py` on their template: dashboard 6/6, alarms 4/4 | **5** | I ran `python3 day9/tests/run_tests.py <their day9/template.yaml>`: **dashboard 6/6, alarms 4/4 -> READY TO DEPLOY**, and `sam validate --lint`: valid SAM template, no lint findings |
| 2 | The dashboard reads in data-flow order; each widget answers one question an on-call person would ask | **5** | Widget titles in order: Batch (processor errors / throttles / dropped) → Container (failed enrich tasks) → Queue (oldest age, depth, DLQ) → Decider (errors, throttles, p95) → Model (recommendation mix + endpoint calls, 5XX, latency) → Warnings and errors across m4, m5, m8. Same order as the data flows, one question each |
| 3 | Every alarm: a runbook line that says what to look at first; thresholds match their Lab 1 worksheet | **4** | All four start "Runbook -" and the numbers match `m9-lab1-akhil.md`: inference-error-rate > 0.8 / 5 periods (`template.yaml:131-132`), task-failed > 0 / 1, decider-errors > 0 / 3, batch-failures > 0 / 1. The decider runbook correctly says record failures show in the queue alarms, not `Errors`. Gaps: the batch-failures runbook says "check raw/ for a file with no manifest" but not the processor DLQ, where a dropped event actually lands; and none links to the threshold's reason |
| 4 | Incident note written BEFORE the reveal; boundary named as `source -> target`; evidence from CloudWatch only | **1** | No `day9/reviews/m9-incident-akhil.md` on the branch (Lab 3 not committed) |
| 5 | IAM: every finding has keep-or-fix with a reason; the fix is deployed and evidenced | **1** | No IAM review and no change to `day4/template.yaml` on the branch |
| 6 | Cost: every WATCH line decided, with a dated price or a measured value | **1** | No cost review on the branch |
| 7 | Nothing left running: `cleanup_day9.sh` left-overs check empty (or why not) | **1** | No cleanup output on the branch, so I can't tell |

**One verdict** (hand over / hand over after fixes / don't hand over): **hand over after fixes.** What is there (Labs 1
and 2) is solid and I'd trust the alarms at 3 a.m.; Labs 3-5 are missing, so the IAM finding and the two cost WATCH
lines are still open in his estate.

**The most important fix:** commit Lab 4. The processor role still has the AWS-managed `AWSLambdaBasicExecutionRole`
(`logs:*` on `*`): replace it with `logs:CreateLogStream` + `logs:PutLogEvents` on the processor's own log group,
deploy, and prove it with `new_stream_check.sh`. On Windows the script can wrongly say "NOT PROVEN … None" because the
CLI paginates `filter-log-events`; keep only the first non-`None` line of that output.

**One thing they did better than you:** his inference-error-rate threshold comes from the arithmetic. He worked out
that one cold wave can spike to ~62 % no_model and set the threshold above it (80 %), with 5 periods on top. Mine is
50 % and relies only on the 5 consecutive periods to ignore a cold wave, so a cold start spread over several minutes
of steady traffic could still page. His number would not.
