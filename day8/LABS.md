# Day 8 · Module 8 · Real-time inference on AWS

Today step 5e of the refund decider asks a model. A refund the rules would APPROVE is scored by a SageMaker Serverless
endpoint first: low risk is approved, medium and high risk are held for a reviewer, and if the model can't answer in
time the refund is held too (`R-NOMODEL`). Every call logs its model version and latency, and the per-class metric comes
from the log line itself (Embedded Metric Format, logging contract v1.3).

| Lab | What you do | Where |
|---|---|---|
| 0 | Sync, branch, deploy the stack without a model (it builds while we talk) | AWS |
| 1 | Where should the model run? Lambda vs SageMaker, and the time budget (HITL) | local |
| 2 | Publish the model artefact, deploy the endpoint, call it cold and warm | AWS |
| 3 | `risk.py`: features, bands, decisions, 23 golden cases | local |
| 4 | Step 5e in the decider + `emf.py`: 35 tests, deploy, 7 stories, the metric, the inference records | AWS |
| 5 | The fallback: a model that can't answer, then review and clean up | AWS |

Run everything from the repo root. `<id>` is your learner id.

## Lab 0 - sync, branch, deploy

```bash
source .venv/bin/activate                      # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>                # sets L
git add day7; git commit -m "m7: $L"; git push # yesterday's work first: three steps, so the push runs even if nothing is new
git checkout main && git pull
git checkout -b day8-$L
pip install -q -r requirements.txt
python3 day8/tests/run_tests.py                # decide 24/24 (given), risk 0/23, decider 9/35 -> keep going

export AWS_PROFILE=accelya                     # standard sandbox
aws sts get-caller-identity --query Account --output text   # must match the account shown in Pluralsight
source day8/scripts/env.sh <id>                # "stack accelya-m8-<id> not deployed yet"
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD))
#   about 5 minutes: Day 7's decider (given), three Firehose streams, the SageMaker role. No endpoint yet: ModelVersion=none
source day8/scripts/env.sh <id>                # API, Q, INBOX, B, FN printed; model: EP=none  MV=none
```

## Lab 1 - where should the model run? (HITL)

Score two ways to host `refund-risk` against six criteria, then fill in the time budget. Facts:
`day8/model/MODEL_CARD.md`, `docs/REFERENCE_ARCHITECTURE.md` hop 5. No AWS.

```bash
cp day8/design/m8-lab1.template.md day8/design/m8-lab1-$L.md
# fill it in: the six criteria, your choice and the one fact that decided it, then the budget table
git add day8/design && git commit -m "m8 lab1: $L hosting choice" && git push -u origin day8-$L
```

## Lab 2 - publish the model, deploy the endpoint

The model is an artefact with a version, like the image on Day 5: published once, never overwritten.

```bash
python3 day8/scripts/publish_model.py          # refund-risk-v1: published … bytes (sha256 …) s3://$B/models/refund-risk/refund-risk-v1/model.tar.gz
python3 day8/scripts/publish_model.py          # again: "already published, same bytes"

# the endpoint: about 5 minutes. Start Lab 3 while it builds
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD) ModelVersion=refund-risk-v1)
source day8/scripts/env.sh <id>                # model: EP=accelya-m8-<id>-refund-risk  MV=refund-risk-v1
aws sagemaker describe-endpoint --endpoint-name $EP --query '[EndpointStatus,ProductionVariants[0].CurrentServerlessConfig.MemorySizeInMB,ProductionVariants[0].CurrentServerlessConfig.MaxConcurrency]' --output text   # InService 2048 5

python3 day8/scripts/invoke_model.py           # call 1 is a cold start (seconds, or an error); calls 2 and 3 are warm
python3 day8/scripts/invoke_model.py --leak    # a passenger name next to the features: refused (ModelError), never scored
```

## Lab 3 - risk.py: features, bands, decisions

Write `day8/src/decider/risk.py` with your assistant (prompt **Part A**). Its docstring is the specification.

```bash
python3 day8/tests/run_tests.py                # risk 23/23 (decider still keep going)
git add day8/src/decider/risk.py && git commit -m "m8 lab3: $L risk 23/23" && git push
```

## Lab 4 - the model in the decision

Write `assess()` in `day8/src/decider/handler.py` and `metric_fields()` in `day8/src/decider/emf.py` with your
assistant (prompt **Part B**). The handler's docstring (step 5e) and `emf.py`'s docstring are the specification.

```bash
python3 day8/tests/run_tests.py                # decide 24/24, risk 23/23, decider 35/35 -> READY TO DEPLOY
git add day8 && git commit -m "m8 lab4: $L decider 35/35" && git push

# redeploy: your code, the SAME model version. Write the pin every time, so the command says what is deployed
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD) ModelVersion=refund-risk-v1)
aws lambda get-function-configuration --function-name $FN --query 'Environment.Variables.[CODE_VERSION,MODEL_VERSION,MODEL_TIMEOUT_MS]' --output text

# a serverless endpoint scales to zero when idle: wake it, then 6 stories through the API and a replay
python3 day8/scripts/invoke_model.py --warm
python3 day8/scripts/publish_events.py --run $L-d8-001    # 7 events, 6 via the API: HTTP 200: 6
sleep 30
python3 day8/scripts/lambda_logs.py 10 | python3 day8/scripts/check_decisions.py $L-d8-001   # 7/7 ALL AS EXPECTED
python3 day8/scripts/lambda_logs.py 10 | python3 day2/scripts/check_logs.py -                # contract v1.3: CONFORMANT
python3 day8/scripts/lambda_logs.py 10 | grep '"inference.scored"' | head -1                 # one line: the log AND the metric

python3 day8/scripts/metrics.py 15             # PutMetricData allowed: no. recommendation_count per class, from the lines
python3 day8/scripts/inbox.py $INBOX           # 3 MANUAL_REVIEW: R-RISK, R-RISKHIGH, R-HIGHVALUE; masked PNRs
sleep 60; aws s3 ls s3://$B/inference/ --recursive | awk '{print $4}'   # inference/ingest_dt=<today>/…gz
aws s3 cp s3://$B/$(aws s3 ls s3://$B/inference/ --recursive | awk '{print $4}' | head -1) - | gunzip | head -1   # features + score, no names
```

## Lab 5 - the fallback, then review and clean up

The model is late: a 1 ms read timeout stands in for a slow or cold endpoint. Nothing is retried and nothing is
approved blind: every refund the model would have scored is held for a reviewer, and the rules-only decisions don't change.

```bash
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD) ModelVersion=refund-risk-v1 ModelTimeoutMs=1)
python3 day8/scripts/publish_events.py --run $L-d8-002 --fallback   # 5 events: HTTP 200: 5
sleep 30
python3 day8/scripts/lambda_logs.py 10 | python3 day8/scripts/check_decisions.py $L-d8-002   # 5/5: three R-NOMODEL, highvalue and noshow unchanged
python3 day8/scripts/lambda_logs.py 10 | grep '"inference.failed"' | head -1                 # WARNING, error_code timeout, model_version, its own _aws block
python3 day8/scripts/lambda_logs.py 10 | grep '"refund.decided"' | grep "$L-d8-002" | grep -c R-NOMODEL   # EXACTLY 3: this run's outcomes
python3 day8/scripts/inbox.py $INBOX           # 4 MANUAL_REVIEW: 3 x R-NOMODEL, R-HIGHVALUE
python3 day8/scripts/metrics.py 30             # no_model now appears in the aggregate (attempts, all runs in the window: no run id on a metric)

# put the budget back. sam deploy KEEPS a parameter's previous value when you leave it out: 2000 has to be written
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD) ModelVersion=refund-risk-v1 ModelTimeoutMs=2000)
aws lambda get-function-configuration --function-name $FN --query 'Environment.Variables.MODEL_TIMEOUT_MS' --output text   # 2000

cp day8/reviews/m8-review.template.md day8/reviews/m8-review-$L.md
# review a neighbour's branch: risk.py, assess(), emf.py, their Lab 4 and Lab 5 evidence
git add day8/reviews && git commit -m "m8 lab5: $L review" && git push
bash day8/scripts/cleanup_day8.sh $L           # empties the bucket, deletes the stack AND the endpoint; the left-overs check prints nothing
git status                                     # nothing to commit
```
