# Day 10 run sheet: the sandbox session (written for the executing assistant)

**Read this first, all of it, before the first command.** The design is approved and the code is written and tested
offline. This session *runs* it in a 3-hour sandbox and collects evidence. It does **not** redesign anything.

- Design: `day10/design/m10-plan-rohitb.md` (§3.0-3.4)
- Defence: `day10/design/m10-defence-rohitb.md`
- Code: `day10/capstone/` (`capstone_flow.py`, `replay.py`, `audit.py`, `drill.py`, `sql/11-15`, `test_capstone.py`)

## 0. Rules for this session (non-negotiable)

1. **Never `git push`** or anything that changes the remote. Commit locally; give the user the push command.
2. **Never print, echo or save credentials.** The user enters AWS keys themselves. `$KEY` (API key) is never printed.
3. **No Bedrock calls at all.** None are needed today.
4. **Ask the user first** before: deleting anything in AWS (`cleanup_day10.sh`, `drill.py --dispose --yes`), running
   `git checkout -- day4 day5 day8`, and `inbox.py` (it deletes what it reads; ask once for the whole session).
5. **Announce each command** in one line (what it does, about how long) before running it. Commands over 2 minutes run
   in the background, and you wait for the completion notice. Never poll in a sleep loop.
6. **Do not change the design.** Allowed edits: the `.sql` files (syntax fixes only, the same fix in every file that
   shares the CTE), `day10/design/m10-trace-rohitb.md`, `day10/reviews/*-rohitb.md`, and the `[run]` evidence cells in
   the defence pack. Fix a bug in a `.py` script only if it blocks the run. Then re-run
   `python day10/capstone/test_capstone.py` and record the fix in the plan's "as built" appendix.
7. **Never edit given code:** day4/, day5/, day8/, day9/ and `day10/scripts`, `day10/tests`, `day10/template.yaml`.
8. If a step's result differs from **Expect**, stop. Read the "If not" column, and do not improvise a new path.
   Report to the user with the exact output line.

**Shell:** Git Bash from the repo root. Use `python` (not `python3`) and prefix every Python command with
`PYTHONUTF8=1`. Every new shell needs, **in this order**:
```bash
export AWS_PROFILE=accelya
export MSYS2_ENV_CONV_EXCL='LG;LG4;LG5'   # else Git Bash hands Python "C:/Program Files/Git/aws/lambda/..." (verified 13-Dec)
export MSYS_NO_PATHCONV=1                 # same for /aws/... arguments to the aws CLI
set -o pipefail                           # so "cmd | tee file" returns cmd's exit code, not tee's
source day10/scripts/env.sh rohitb
```
After every teed command, read the exit code with `echo "exit $?"`. The exit-code tables depend on it.

**Evidence:** tee every evidence command into `day10/runs/evidence/` (gitignored). The committed notes quote from those
files. Create the folder with `mkdir -p day10/runs/evidence`. Below, `EV=day10/runs/evidence`.

**Tables:** inside a table cell, `\|` is a plain pipe `|` (markdown escaping). Type `|`, not the backslash.

**Run ID:** `rohitb-d10-001`. If a run had to be abandoned, use `-002`, and so on; never reuse an ID on another day.

## 1. Time budget (sandbox clock: 3 h; plan: about 2 h 10 min, 50 min spare)

| Phase | Steps | Minutes |
|---|---|---|
| A. Before the sandbox (no clock) | P1-P4 | - |
| B. Deploy | S1-S4 | 20 |
| C. Lab 1: flow and trace | S5-S8 | 25 |
| D. Lab 2: queries and audit | S9-S11 | 15 |
| E. Lab 3: replay | S12-S13 | 15 |
| F. Bonus: drills (poison waits 15 min; fill notes meanwhile) | S14-S17 | 25 |
| G. Cost, alarms, notes | S18-S19 | 20 |
| H. Commit, then cleanup (with the user's OK) | S20-S21 | 15 |

**Hard stops:** at 2 h 30 min on the clock, skip whatever is left of phase F and go straight to G and H. Cleanup must
start before 2 h 45 min.

## 2. Phase A: before the sandbox (local, free)

| Step | Command | Expect | If not |
|---|---|---|---|
| P1 | `git status --short` and `git branch --show-current` | branch `day10-rohitb`; the only changes are the known untracked or modified given files (day3/, day4/) | stop, show the user |
| P2 | `PYTHONUTF8=1 python day10/capstone/test_capstone.py` | `Ran 21 tests ... OK` | stop: do not go to AWS with failing checks |
| P3 | `PYTHONUTF8=1 python day10/tests/run_tests.py` and `PYTHONUTF8=1 python day8/tests/run_tests.py` | `determinism 3/3`; `decide 24/24, risk 23/23, decider 35/35` | stop |
| P4 | `PYTHONUTF8=1 python day10/capstone/capstone_flow.py --run rohitb-d10-001 --plan` | 6 PNRs: 1 `high`, 1 `saver`, 4 `other`; "pre-check OK" | exit 10 "not enough free high bookings": journeys have run out. Tell the user; the capstone needs a date before about 21-Dec |

## 3. Phase B: deploy

| Step | Command | Expect | If not |
|---|---|---|---|
| S1 | The **user** sets the keys for profile `accelya` (e.g. `aws configure --profile accelya`). Then `export AWS_PROFILE=accelya; aws sts get-caller-identity --query Account --output text` | a 12-digit account ID (don't save it anywhere) | ask the user to fix the keys |
| S2 | background: `bash day9/scripts/deploy_estate.sh rohitb > $EV/deploy_estate.txt 2>&1` (about 13 min) | last line `ESTATE READY` | read `day9/runs/estate-*.log` for the failing stack; one retry of the same command is safe (re-runs update) |
| S3 | `(cd day10 && sam deploy --template-file template.yaml --stack-name accelya-m10-rohitb --parameter-overrides LearnerId=rohitb --no-fail-on-empty-changeset)` | `Successfully created/updated stack - accelya-m10-rohitb` | read the stack events |
| S4 | `source day10/scripts/env.sh rohitb`, then check that these are non-empty: `for v in API Q DLQ B B4 B5 CL5 TD5 SUBNET5 SG5 EP IDEM TICKETS INBOX OPS LG LG4 LG5 DB10 WG10; do [ -n "${!v}" ] \|\| echo "MISSING $v"; done; [ -n "$KEY" ] && echo "KEY set"` | nothing MISSING; `KEY set`; and `echo "$LG"` starts with `/aws/` | a stack output is missing: the estate is not ready. `$LG` starts with `C:/`: the MSYS line above was skipped; export it and source env.sh again |

**S4b, the SQL smoke test** (1 min, before any data). Do it now, so syntax errors cost nothing later:
`for f in day10/capstone/sql/1*.sql; do PYTHONUTF8=1 python day10/scripts/athena10.py $f --run rohitb-d10-000 2>&1 | tail -2; done | tee $EV/sql_smoke.txt`
**Expect:** 5 x `SUCCEEDED rows=0`. **If FAILED:** read the reason, fix the SQL (rule 6) and re-run. This is the only
untested code (no Trino parser locally), so a fix or two here is normal.

## 4. Phase C: Lab 1, the flow and the trace

| Step | Command | Expect | If not |
|---|---|---|---|
| S5 | baseline: `bash day9/scripts/queues.sh \| tee $EV/queues_before.txt`; `PYTHONUTF8=1 python day9/scripts/alarms.py \| tee $EV/alarms_before.txt` | all queues at 0; alarms OK or INSUFFICIENT_DATA | a non-empty queue: stop, tell the user (it would break the replay gate later) |
| S6 | background: `PYTHONUTF8=1 python day10/capstone/capstone_flow.py --run rohitb-d10-001 2>&1 \| tee $EV/flow.txt` (6-15 min) | lines for steps 1-8; `7 post` HTTP 200 for all 6; exit 0 | see the exit-code table below |
| S7 | wait 2 minutes (Insights lag), then `PYTHONUTF8=1 python day9/scripts/insights.py trace 30 --run rohitb-d10-001 \| tee $EV/trace_run.txt` | lines from LG4 (`file.received`, `zone.written`), LG5 (`file.read`, `job.finished`), and the decider | wait 1 more minute and repeat once |
| S8 | per PNR: pick one `other` PNR (an APPROVE) and the `high` PNR from `day10/runs/rohitb-d10-001.json` (`classes`). Then `PYTHONUTF8=1 python day9/scripts/insights.py trace 30 --run rohitb-d10-001-<PNR> \| tee $EV/trace_<PNR>.txt` for each | APPROVE PNR: `refund.decided` + `inference.scored`; high PNR: `refund.decided` MANUAL_REVIEW R-HIGHVALUE (no `inference.scored`: correct) | the APPROVE PNR shows `R-NOMODEL`: record it honestly (the warm gate passed, but the model was slow later) |

**S8b, the copy-hop query (O2)**, which proves 4 -> 5 from CloudWatch:
```bash
QID=$(aws logs start-query --log-group-names "$LG4" "$LG5" --start-time $(( $(date +%s) - 3600 )) --end-time $(date +%s) \
  --query-string "fields @timestamp, @log, message, correlation_id, key | filter correlation_id like 'rohitb-d10-001' and key like 'rohitb-d10-001.csv' | sort @timestamp asc" \
  --query queryId --output text); sleep 5; aws logs get-query-results --query-id "$QID" --output text | tee $EV/copy_hop.txt
```
**Expect:** m4 `zone.written` (`validated/...`) under `rohitb-d10-001-batch`, and m5 `file.read` with the same key under
`rohitb-d10-001-job`. If the status is `Running`, run the `get-query-results` line again.

**Exit codes of `capstone_flow.py`** (it prints `STOP (<code>): <reason>`):

| Code | Meaning | Do |
|---|---|---|
| 10 | pick or pre-check failed, nothing sent | tell the user (bookings running out, or the date) |
| 11 | m4 upload, manifest timeout or manifest gate | `bash day9/scripts/queues.sh`; if DLQ4 is 0, re-run the **same** command (it resumes); a gate failure: stop and report the reason |
| 12 | 4 -> 5 copy | stop and report; never delete objects to retry |
| 13 | m5 run-task or its gates | report the `stoppedReason`; one re-run of the same command is safe |
| 14 | model not warm | wait 1 minute, re-run the same command (steps 3-5 are skipped as already done) |
| 15 | the API refused an event (4xx) | stop and report the PNR and the code; no retry |
| 16 | API retries exhausted | wait 1 minute, re-run the same command: it sends only events without a 200 |
| 2 | state from another UTC day, or a lost state | new run ID (`-002`), from S6 |

## 5. Phase D: Lab 2, the queries and the audit (start 2 min after the last POST)

| Step | Command | Expect | If not |
|---|---|---|---|
| S9 | `PYTHONUTF8=1 python day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run rohitb-d10-001 \| tee $EV/q11.txt` | 6 rows `evt-rohitb-d10-001-<PNR>`, all `OK`, conflicts 0, original_rows 1, replay_rows 0, guards 0 | `MISSING` with "in flight": wait 2 min, run again. With "DLQ": `queues.sh` then plan O1. Any `OVERLAP`, `EXTRA` or a non-zero guard: stop and report |
| S10 | the same for `12_over_refund`, `13_settlement`, `14_settlement_totals`, `15_open_reviews` (tee each to `$EV/q1N.txt`) | 12: `rows=0`. 13: 1 `OPEN_REVIEW` (high PNR), the rest `REFUND_APPROVED` (a model `R-RISK` review is also correct). 14: `fare_breaks` 0 and `not_decided` 0 on every row (fare_breaks compares the curated fare with the archived event fare: two pipelines). 15: one `H1_REVIEW` row (the high PNR), no `H3_CONFLICT` | report the differing row |
| S10b | with the user's OK (it deletes what it reads): `PYTHONUTF8=1 python day8/scripts/inbox.py $INBOX \| tee $EV/inbox_review.txt` | an `R-HIGHVALUE` MANUAL_REVIEW line with our correlation ID | empty: the SNS filter or a second read; note it |
| S11 | `PYTHONUTF8=1 python day10/capstone/audit.py --run rohitb-d10-001 \| tee $EV/audit.txt` | 6 lines `MATCH`; `audit ...: 6/6`; exit 0 | `PIN_DRIFT`: the deployed decider's reference files differ from the local copies (report both hashes). `MISMATCH`: stop and report; this is a real finding |

## 6. Phase E: Lab 3, the replay

| Step | Command | Expect | If not |
|---|---|---|---|
| S12a | `PYTHONUTF8=1 python day10/capstone/replay.py --run rohitb-d10-001 --check \| tee $EV/replay_check.txt` | `gates OK: G0-G4 passed`; exit 0 | G3 (not flushed): wait 2 min and repeat. G1 (queue not empty): `queues.sh`, wait. Anything else: stop and report |
| S12b | background: `PYTHONUTF8=1 python day10/capstone/replay.py --run rohitb-d10-001 \| tee $EV/replay.txt` (5-12 min) | `send ... 6 events`, `outcomes 6/6`, `verdict UNCHANGED`, exit 0 | exit 4 `INCOMPLETE`: run `--check`; do **not** start another replay before the queue is empty (a new replay gets a new `rp<k>`, which is fine, but gather the evidence first). Exit 4 `CHANGED`: stop and report every `DIFF` and `OUTCOME` line: a real finding |
| S13 | after 2 min: 11 again, `tee $EV/q11_after_replay.txt`; and `insights.py trace 30 --run rohitb-d10-001-rp1- \| tee $EV/trace_replay.txt` | 11: identical except `replay_rows` = 1 on every row. Trace: 6 `refund.duplicate_skipped` | report |

## 7. Phase F: bonus drills (only after S12b's verdict)

| Step | Command | Expect | If not |
|---|---|---|---|
| S14 | `PYTHONUTF8=1 python day10/capstone/drill.py --run rohitb-d10-001 --poison \| tee $EV/drill_poison.txt` (start it first: it needs 12-15 min to reach the DLQ) | `HTTP 200` | report the code |
| S15 | `PYTHONUTF8=1 python day10/capstone/drill.py --run rohitb-d10-001 --conflict \| tee $EV/drill_conflict.txt`; wait 2-3 min; `insights.py trace 10 --run rohitb-d10-001-dr1- \| tee $EV/trace_conflict.txt` | HTTP 200; a decider `refund.conflict` WARNING | report |
| S16 | 11, 12 and 15 again (tee to `$EV/q11_drill.txt` and so on), and `audit.py` again | 11: that PNR `OK` with conflicts 1 and the explain "R-CONFLICT is open". 12: `rows=0`. 15: one `H3_CONFLICT` row. Audit still 6/6 MATCH | report |
| S17 | about 15 min after S14: `insights.py trace 30 --run rohitb-d10-001-dl1- \| tee $EV/trace_poison.txt`; `queues.sh \| tee $EV/queues_poison.txt`; `alarms.py \| tee $EV/alarms_poison.txt`; with the user's OK `inbox.py $OPS \| tee $EV/inbox_ops.txt`; `drill.py --run rohitb-d10-001 --dispose \| tee $EV/dispose_find.txt` | `event.retrying` x4, then `event.dead_lettering`; DLQ visible 1; `dlq-not-empty` in ALARM, and probably also `oldest-message-age` (the message waited about 12 min on the main queue; threshold 300 s), with their ALARM and later OK lines in the ops inbox; dispose finds 1 message | not yet in the DLQ: wait 3 more minutes. Retries without a dead-letter line: report |
| S17b | **ask the user**, then `drill.py --run rohitb-d10-001 --dispose --yes \| tee $EV/dispose.txt`; `queues.sh` | `1 poison message(s) ... DELETED`; DLQ 0 | report |

## 8. Phase G: cost, alarms, notes

| Step | Do |
|---|---|
| S18 | `PYTHONUTF8=1 python day9/scripts/cost_check.py \| tee $EV/cost.txt`; `PYTHONUTF8=1 python day9/scripts/alarms.py --history \| tee $EV/alarms_history.txt` |
| S19 | Fill in the notes from the evidence files, quoting lines (IDs and counts, no passenger data): **(a)** `cp day10/design/m10-trace.template.md day10/design/m10-trace-rohitb.md`, then fill sections 1-3 (section 1: S7, S8, S8b; section 2: S9, S10; section 3: S12, S13). **(b)** `day10/reviews/m10-walkthrough-rohitb.md`: replace each `[run]` with the real line. **(c)** the `[run]` cells of `day10/design/m10-defence-rohitb.md` §2 and §5. **(d)** `day10/reviews/m10-backlog-rohitb.md`: add anything the run revealed. **(e)** the plan's "as built" appendix: the date of the run, and any fix made today. |

## 9. Phase H: commit, then cleanup

| Step | Command | Note |
|---|---|---|
| S20 | `git add day10/capstone day10/design day10/reviews day10/takehome/readiness-rohitb.md`; `git status --short` (nothing from day3/, day4/, day5/, day8/ staged); then `git commit -m "m10 part A+B: rohitb"` with the attribution trailer the session requires | never `git add .` or `-A`. Then print for the user: `git push -u origin day10-rohitb` |
| S21 | **with the user's explicit OK** (it deletes every stack): `bash day10/scripts/cleanup_day10.sh rohitb \| tee $EV/cleanup.txt`; then, also with the OK, `git checkout -- day4 day5 day8`; `git status` | the last line of cleanup prints nothing (no stack left). The user pushes. |

## 10. What "done" looks like

- **Evidence:** 25-30 files in `day10/runs/evidence/`.
- **Committed notes:**
  - `m10-trace-rohitb.md`, with sections 1-3 filled;
  - the walkthrough file and the backlog file;
  - the defence pack, with no `[run]` placeholders left.
- **Headline numbers:**
  - 11 shows 6/6 OK; 12 shows 0 rows;
  - replay verdict UNCHANGED, with 6/6 `refund.duplicate_skipped`;
  - audit 6/6 MATCH;
  - the conflict drill is caught by 11 and 15;
  - the poison drill shows DLQ, alarm, then disposition;
  - determinism 3/3.
- **Branch:** `day10-rohitb` has the commit locally, and the user has the push command.
- **Sandbox:** no stack is left in AWS.
