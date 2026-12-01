# Day 7 · Module 7 · Agentic event processing patterns

Today the Day 6 consumer becomes the **refund decider**: hop 5 of `docs/REFERENCE_ARCHITECTURE.md`, steps 5a-5h.
It archives, checks idempotency, validates, loads the ticket, decides, commits, emits and marks, and every failed
attempt leaves a line that rebuilds the dead-letter trail from the logs alone.

| Lab | What you do | Where |
|---|---|---|
| 0 | Sync, branch, deploy the stack (it builds while we talk) | AWS |
| 1 | Two processor patterns from your assistant; choose one with the HITL template | local |
| 2 | `decide.py`: rules + ticket state machine, 24 golden cases | local |
| 3 | `handler.py`: steps 5a-5h, 18 tests, deploy, publish 13 stories, check every one | AWS |
| 4 | A poison event: DLQ, the trail from Logs Insights, the alarm | AWS |
| 5 | Review a neighbour, clean up | AWS |

Run everything from the repo root. `<id>` is your learner id.

## Lab 0 - sync, branch, deploy

```bash
source .venv/bin/activate                      # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>                # sets L
git add day6; git commit -m "m6: $L"; git push # yesterday's work first: three steps, so the push runs even if nothing is new
git checkout main && git pull
git checkout -b day7-$L
pip install -q -r requirements.txt
python3 day7/tests/run_tests.py                # decide 0/24, decider 0/18 -> keep going

export AWS_PROFILE=accelya                     # standard sandbox
aws sts get-caller-identity --query Account --output text   # must match the account shown in Pluralsight
source day7/scripts/env.sh <id>                # "stack accelya-m7-<id> not deployed yet"
(cd day7 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD))
#   about 5 minutes: two DynamoDB tables, two Firehose streams, two topics, three alarms, the API, the queues, the Lambda
source day7/scripts/env.sh <id>                # now prints API, Q, DLQ, INBOX, OPS, IDEM, TICKETS, B, FN, ALARM
```

## Lab 1 - pick a processor pattern (HITL)

Ask your assistant for two versions of the refund decider (prompt **Part 0**): a **Direct Consumer** (one Lambda,
service modules called in order) and an **Orchestrator** (the Lambda starts a Step Functions workflow per event).
Then score both with the template. No AWS.

```bash
cp day7/design/m7-lab1.template.md day7/design/m7-lab1-$L.md
# fill it in from the two variants: the six criteria, your score, your choice and the one fact that decided it
git add day7/design && git commit -m "m7 lab1: $L pattern choice" && git push -u origin day7-$L
```

## Lab 2 - decide(): the rules and the ticket state machine

Write `day7/src/decider/decide.py` with your assistant (prompt **Part A**). Its docstring is the specification.

```bash
python3 day7/tests/run_tests.py                # decide 24/24 (decider still 0/18)
git add day7/src/decider/decide.py && git commit -m "m7 lab2: $L decide 24/24" && git push
```

## Lab 3 - the decider, deployed, and 13 stories through it

Write `day7/src/decider/handler.py` with your assistant (prompt **Part B**). Its docstring is the specification.

```bash
python3 day7/tests/run_tests.py                # decide 24/24, decider 18/18 -> READY TO DEPLOY
git add day7 && git commit -m "m7 lab3: $L decider 18/18" && git push

# redeploy: your decide() and handler, tagged with the commit you just pushed (about 1 minute)
(cd day7 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD))
aws lambda get-function-configuration --function-name $FN --query Environment.Variables.CODE_VERSION --output text   # = git rev-parse --short HEAD

# 10 stories through the API, then a replay, a conflict and an API bypass straight to the queue
python3 day7/scripts/publish_events.py --run $L-d7-001    # 13 events, 10 via the API: HTTP 200: 10
sleep 30
python3 day7/scripts/lambda_logs.py 10 | python3 day7/scripts/check_decisions.py $L-d7-001   # 13/13 ALL AS EXPECTED
python3 day7/scripts/lambda_logs.py 10 | python3 day2/scripts/check_logs.py -                # contract v1.2: CONFORMANT

# what each part of the system now holds
python3 day7/scripts/inbox.py $INBOX           # 4 MANUAL_REVIEW: R-HIGHVALUE, R-UNKNOWN, R-FAREMISMATCH, R-CONFLICT; masked PNRs
aws dynamodb scan --table-name $IDEM --select COUNT --query Count       # 10: one per decided event_id (no replay, no conflict)
aws dynamodb scan --table-name $TICKETS --select COUNT --query Count    # 8: one per ticket
aws s3 ls s3://$B/quarantine/ --recursive | awk '{print $4}'            # quarantine/schema/evt-<pnr>-01.json: the bypass
sleep 60; aws s3 ls s3://$B/decisions/ --recursive | awk '{print $4}'   # decisions/ingest_dt=<today>/…gz
aws s3 cp s3://$B/$(aws s3 ls s3://$B/decisions/ --recursive | awk '{print $4}' | head -1) - | gunzip | head -1   # pins, no names
```

## Lab 4 - a poison event, the dead-letter trail, the alarm

A cancellation arrives for a ticket that isn't in the booking reference. Retrying might help (the booking sync may be
late), so the decider raises: five attempts, then the DLQ. On-call gets the alarm and rebuilds the trail from the logs
**without opening the body**. The decider's `event.dead_lettering` line says the last attempt FAILED; it can't say the
message moved. So `dlq_watch.py` polls the DLQ (metadata only) and logs `dlq.observed` the first time it sees the
message: per message, by correlation_id and message_id, in the logs where your query can find it.

```bash
python3 day7/scripts/publish_events.py --run $L-d7-002 --poison      # prints the poison's correlation_id: $L-d7-002-PZN002
python3 day7/scripts/dlq_watch.py $L-d7-002    # about 3 min: "first observed in DLQ <ts> message_id … from …refund-events.fifo (body not read)"

# write day7/queries/dead_letter_trail.query with your assistant (prompt Part C) while CloudWatch catches up.
# The alarm: SQS metrics arrive per minute, minutes behind; allow up to 8 minutes
for i in $(seq 1 16); do s=$(aws cloudwatch describe-alarms --alarm-names $ALARM --query 'MetricAlarms[0].StateValue' --output text); echo "$s"; [ "$s" = ALARM ] && break; sleep 30; done
python3 day7/scripts/inbox.py $OPS             # accelya-m7-<id>-dlq-not-empty: OK -> ALARM
python3 day7/scripts/trail.py $L-d7-002-PZN002                 # 5 attempts + dlq.observed, from logs alone; trail 7/7 MEETS THE STANDARD
python3 day7/scripts/lambda_logs.py 20 | python3 day7/scripts/check_decisions.py $L-d7-002   # 14/14: the poison dead-lettered
git add day7 && git commit -m "m7 lab4: $L dead-letter trail 7/7" && git push
```

## Lab 5 - review, then clean up

```bash
cp day7/reviews/m7-review.template.md day7/reviews/m7-review-$L.md
# review a neighbour's branch: decide.py, handler.py, the query, their Lab 3 and Lab 4 evidence
git add day7/reviews && git commit -m "m7 lab5: $L review" && git push
bash day7/scripts/cleanup_day7.sh $L           # empties the bucket, deletes the stack; the left-overs check prints nothing
git status                                     # nothing to commit
```
