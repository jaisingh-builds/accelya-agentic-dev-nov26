# Day 9 · Module 9 · Observability, security and cost

Days 4-8 built an estate: a batch processor (Module 4), a container job (Module 5) and the real-time refund decider
with its model (Modules 6-8). Today you run it the way an operations team does. You redeploy it from the reviewed
solutions, put one dashboard and an alarm set on it, then find a fault nobody tells you about from CloudWatch alone.
Last, you review who may do what (IAM) and what it costs.

| Lab | What you do | Where |
|---|---|---|
| 0 | Sync, branch, deploy the whole estate (it builds while we talk, about 13 minutes) | AWS |
| 1 | What should wake someone up? Thresholds for seven alarms (HITL) | local |
| 2 | The dashboard and four alarms: checker 6/6 + 4/4, deploy, first traffic | AWS |
| 3 | The incident: one sealed fault, found from telemetry only, a two-line note, then restore | AWS |
| 4 | IAM review and one fix; the cost checklist | AWS |
| 5 | Review a neighbour, clean up everything | AWS |

Run everything from the repo root. `<id>` is your learner id. Run ids: `$L-d9-001`, `$L-d9-002`, …

## Lab 0 - sync, branch, deploy the estate

```bash
source .venv/bin/activate                      # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>                # sets L
git add day8; git commit -m "m8: $L"; git push # yesterday's work first
git checkout main && git pull
git checkout -b day9-$L
pip install -q -r requirements.txt             # adds PyYAML (the Day 9 checker reads the template)
python3 day9/tests/run_tests.py                # dashboard 1/6, alarms 0/4 -> NOT READY: that is Lab 2

export AWS_PROFILE=accelya                     # standard sandbox
aws sts get-caller-identity --query Account --output text   # must match the account shown in Pluralsight
bash day9/scripts/deploy_estate.sh $L          # about 13 minutes, three stacks in parallel; start Lab 1 meanwhile
#   last lines:  accelya-m4-<id> CREATE_COMPLETE / accelya-m5-<id> CREATE_COMPLETE / accelya-m8-<id> UPDATE_COMPLETE
#                pushed accelya-m5-<id>-enrich:v1 ...   ESTATE READY
source day9/scripts/env.sh $L                  # four lines: batch, container, events (EP=…-refund-risk MV=refund-risk-v1), ops
```

`deploy_estate.sh` copies the reviewed Day 4, 5 and 8 code from `day9/given/` into `day4/`, `day5/` and `day8/`.
Those copies are not today's work: commit `day9/` only. If a stack fails, `day9/runs/estate-<batch|container|events>.log`
says why; re-running the script is safe.

## Lab 1 - what should wake someone up? (HITL)

```bash
cp day9/design/m9-lab1.template.md day9/design/m9-lab1-$L.md
# fill it in with your assistant (prompt Part 0): seven rows, each number with the fact behind it, and the four questions
git add day9/design && git commit -m "m9 lab1: $L thresholds" && git push -u origin day9-$L
```

## Lab 2 - one dashboard, four alarms

`day9/template.yaml` is the m9 stack. It owns no workload: it reads the m4, m5 and m8 metrics and logs by name, and
sends every alert to the m8 ops topic, so one inbox shows everything. Given: the topic policy, the rule that turns a
failed enrich task into an event (`TaskFailedRule`), and the dashboard with its batch widget. Yours: five widgets and
four alarms (prompt **Part A**, with your Lab 1 thresholds).

```bash
python3 day9/tests/run_tests.py                # Day 9: dashboard 6/6, alarms 4/4 -> READY TO DEPLOY
git add day9/template.yaml && git commit -m "m9 lab2: $L dashboard 6/6 alarms 4/4" && git push

(cd day9 && sam deploy --template-file template.yaml --stack-name $S9 $F --parameter-overrides LearnerId=$L)
python3 day9/scripts/alarms.py                 # 7 alarm(s), 0 in ALARM (the 3 m8 alarms + your 4)

python3 day9/scripts/traffic.py --run $L-d9-001
#   events     8 cancellations via the API: HTTP 200: 8
#   batch      s3://accelya-m4-<id>-<acct>/raw/ticket_issue_AI_2026-11-25.csv  (correlation <id>-d9-001-batch)
#   container  task …  (correlation <id>-d9-001-job)
sleep 120
python3 day9/scripts/insights.py by_message 10 # m4 file.processed, m5 job.finished, m8 refund.decided x8, inference.scored
python3 day9/scripts/insights.py trace 10 --run $L-d9-001   # the round end to end, in time order, across all three
python3 day9/scripts/alarms.py                 # still 0 in ALARM
```

Open the dashboard: CloudWatch -> Dashboards -> `accelya-m9-<id>`. Every widget should have a point for this round.

## Lab 3 - the incident

The trainer gives you a code. `incident.py` breaks one thing in YOUR estate, outside CloudFormation, the way a manual
change or a bad release does. You don't know what. Find it from the dashboard, the alarms, the ops inbox and the logs,
never from the configuration or the code: on-call has no diff to read at 3 a.m.

```bash
python3 day9/scripts/incident.py inject <code>
python3 day9/scripts/traffic.py --run $L-d9-002 --rounds 3   # three waves, 45 s apart (about 2 minutes)

# now investigate for 10 minutes, every minute or two. The first alarm is a LEAD: line its time up with the logs.
# Fast faults alarm in 2-3 minutes. Slow (queue) faults alarm at about 7 minutes and reach a DLQ at about 18: for those,
# write line 1 from the retry log lines and the rising queue-age widget; the alarm confirms it later.
python3 day9/scripts/alarms.py --history       # a count alarm goes back to OK the next quiet minute: read the history
python3 day9/scripts/ops_inbox.py              # every alarm change AND every failed task, oldest first (read once: it empties)
python3 day9/scripts/insights.py errors 15
python3 day9/scripts/insights.py by_message 15
python3 day9/scripts/insights.py trace 15 --run $L-d9-002

cp day9/reviews/m9-incident.template.md day9/reviews/m9-incident-$L.md
# write the two lines and the table (prompt Part B: paste telemetry, not code). BEFORE the reveal:
git add day9/reviews/m9-incident-$L.md && git commit -m "m9 lab3: $L incident note" && git push

python3 day9/scripts/incident.py reveal        # what was broken, at which boundary, and the evidence it left
python3 day9/scripts/incident.py restore       # puts the CONFIGURATION back. It doesn't empty a DLQ or re-decide a held refund.

# recovery: done = a fresh run that goes all the way through + a written decision for every failed item
python3 day9/scripts/traffic.py --run $L-d9-003
sleep 180; python3 day9/scripts/insights.py trace 5 --run $L-d9-003   # m4 file.*, m5 job.finished, m8 refund.decided for each PNR
bash day9/scripts/queues.sh                    # events queue, its DLQ, the processor DLQ: explain every non-zero count
#   timed-out model calls: R-NOMODEL refunds stay MANUAL_REVIEW -> a person decides them (python3 day8/scripts/inbox.py $INBOX)
#   dropped S3 upload: the processor DLQ holds the event; read its object key; confirm that file's outcome (copy it to raw/ again
#     if needed), then delete ONLY that verified message by its receipt handle. Never purge-queue: it removes every message.
#   records that kept failing: a held record is retried after its 180 s visibility timeout; events DLQ > 0 -> redrive it
#     (Day 6 Lab 3) and trace those PNRs
python3 day9/scripts/alarms.py                 # alarms clear on their own windows; recovery = the fresh trace + the dispositions
# finish the note: boundary right?, the recovery evidence (trace line, queue counts, dispositions), one change. Commit again.
```

## Lab 4 - IAM and cost

```bash
python3 day9/scripts/iam_review.py             # every role of m4, m5 and m8: trust, managed policies, FINDINGs, OKs
cp day9/reviews/m9-iam-review.template.md day9/reviews/m9-iam-review-$L.md
```

Fix one finding: the batch processor's role uses the AWS-managed `AWSLambdaBasicExecutionRole`, which may create any
log group and write to any log stream in the account. Replace it with two actions on its own log group (prompt **Part C**).
Don't re-run `deploy_estate.sh` afterwards: it copies the given template back.

```bash
(cd day4 && sam build && sam deploy --stack-name $S4 $F --parameter-overrides LearnerId=$L)
python3 day9/scripts/iam_review.py | grep -A3 ProcessorRole      # no managed policy, no FINDING for it
bash day9/scripts/new_stream_check.sh          # OK: NEW stream ... created after the fix, and the line is in it
#   a NEW stream proves logs:CreateLogStream, the line in it proves logs:PutLogEvents (a warm Lambda would reuse an old stream)

python3 day9/scripts/cost_check.py             # Logs, Lambda, SQS, containers, Athena, model, S3, CloudWatch
cp day9/reviews/m9-cost-review.template.md day9/reviews/m9-cost-review-$L.md
# decide every WATCH line and three CHECK lines (prompt Part D); paste both outputs into the reviews
git add day4/template.yaml day9/reviews && git commit -m "m9 lab4: $L iam + cost" && git push
```

## Lab 5 - review, then clean up everything

```bash
cp day9/reviews/m9-review.template.md day9/reviews/m9-review-$L.md
python3 day9/tests/run_tests.py <path to your neighbour's day9/template.yaml>   # check 1 of the review
git add day9/reviews && git commit -m "m9 lab5: $L review" && git push
export AWS_PROFILE=accelya                     # a new terminal has no profile: the cleanup would run as someone else
export AWS_PROFILE=accelya                     # a new terminal has no profile: the cleanup would run as someone else
bash day9/scripts/cleanup_day9.sh $L           # m9 first, then m4, m5 and m8 in parallel; the left-overs check prints nothing
git status                                     # day4/day5/day8 copies from day9/given: git checkout -- day4 day5 day8
```
