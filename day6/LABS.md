# Day 6 labs - copyable commands

Run everything from the repo root, with the venv active. `<id>` is your learner id (e.g. `priya`).
All labs use the **standard** sandbox. Today builds hops 1-3 of `docs/REFERENCE_ARCHITECTURE.md` plus the archive:
API Gateway (schema-validated) -> SQS FIFO (group = pnr, dedup = event_id) -> Lambda consumer -> Firehose archive.

## Lab 0 - sync, then start the deploy (it runs while we talk)

```bash
source .venv/bin/activate                      # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>                # sets L
git add day5; git commit -m "m5: $L"; git push # yesterday's work first: three steps, so the push runs even if nothing is new
git checkout main && git pull
git checkout -b day6-$L
pip install -q -r requirements.txt             # adds fastjsonschema 2.21.2
python3 day6/tests/run_tests.py                # consumer 0/14, schema 8/30 -> keep going

export AWS_PROFILE=accelya                     # standard sandbox
aws sts get-caller-identity --query Account --output text   # must match the account shown in Pluralsight
source day6/scripts/env.sh <id>                # "stack accelya-m6-<id> not deployed yet"
(cd day6 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L)
#   about 4-5 minutes (API Gateway, Firehose, two FIFO and two Standard queues, the Lambda). Then:
source day6/scripts/env.sh <id>                # now prints API, Q, DLQ, SQ, SDLQ, SFIFO, B, FN
```
The starter consumer deploys fine; it only fails if a message reaches it. Lab 3 replaces it.

## Lab 1 - SQS by hand (scratch queues, no consumer)

```bash
# 1. Standard queue: visibility timeout 10 s, maxReceiveCount 3 -> scratch DLQ
aws sqs send-message --queue-url $SQ --message-body '{"event_id":"evt-SCRTCH-01"}' \
  --message-attributes "correlation_id={DataType=String,StringValue=$L-d6-s01}" --query MessageId --output text
aws sqs receive-message --queue-url $SQ --attribute-names ApproximateReceiveCount --message-attribute-names correlation_id \
  --query 'Messages[0].{body:Body,receives:Attributes.ApproximateReceiveCount,cid:MessageAttributes.correlation_id.StringValue}'
aws sqs receive-message --queue-url $SQ --query 'Messages[0].Body'                       # null: it's invisible for 10 s
sleep 11; aws sqs receive-message --queue-url $SQ --attribute-names ApproximateReceiveCount --query 'Messages[0].Attributes.ApproximateReceiveCount'   # "2"
sleep 11; aws sqs receive-message --queue-url $SQ --attribute-names ApproximateReceiveCount --query 'Messages[0].Attributes.ApproximateReceiveCount'   # "3"
sleep 11; aws sqs receive-message --queue-url $SQ --attribute-names ApproximateReceiveCount --query 'Messages[0].Attributes.ApproximateReceiveCount'   # null
aws sqs get-queue-attributes --queue-url $SDLQ --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text   # 1

# 2. redrive it back to the source queue
aws sqs start-message-move-task --source-arn $SDLQ_ARN --query TaskHandle --output text
sleep 8; aws sqs list-message-move-tasks --source-arn $SDLQ_ARN --query 'Results[0].{status:Status,moved:ApproximateNumberOfMessagesMoved}'   # COMPLETED, 1
aws sqs receive-message --queue-url $SQ --attribute-names ApproximateReceiveCount --message-attribute-names correlation_id \
  --query 'Messages[0].{body:Body,receives:Attributes.ApproximateReceiveCount,cid:MessageAttributes.correlation_id.StringValue}'   # back: receives 1, same cid

# 3. FIFO queue: two groups, then the same deduplication id twice
for m in A:a1:evt-AAAAAA-01 A:a2:evt-AAAAAA-02 B:b1:evt-BBBBBB-01 A:a1:evt-AAAAAA-01; do
  g=${m%%:*}; r=${m#*:}; d=${r%%:*}; e=${r#*:}
  aws sqs send-message --queue-url $SFIFO --message-body "{\"event_id\":\"$e\"}" --message-group-id $g \
    --message-deduplication-id $d --query '{id:MessageId,seq:SequenceNumber}' --output text
done                                                                                     # the 4th send returns the 1st MessageId
aws sqs get-queue-attributes --queue-url $SFIFO --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text   # 3
for i in 1 2 3; do aws sqs receive-message --queue-url $SFIFO --wait-time-seconds 2 --attribute-names MessageGroupId \
  --query 'Messages[0].{body:Body,group:Attributes.MessageGroupId}' --output text; done    # A1 and B1 (any order: FIFO orders within a group only), then None: A2 waits behind A1
```
Write what you saw in `day6/design/m6-lab1-<id>.md` (copy the template first):
```bash
cp day6/design/m6-lab1.template.md day6/design/m6-lab1-$L.md
git add day6/design && git commit -m "m6 lab1: $L sqs by hand" && git push -u origin day6-$L
```

## Lab 2 - the event contract

Write `day6/src/consumer/schemas/cancellation-event.v1.json` with your assistant (prompt `day6/prompts/m6-prompts.md`,
**Part A**). It is the API Gateway model AND the consumer's validator, so it must be JSON Schema **draft-04**.
```bash
python3 day6/scripts/check_schema.py           # schema: 30/30 checks pass
git add day6/src/consumer/schemas && git commit -m "m6 lab2: $L schema 30/30" && git push
```

## Lab 3 - the consumer, then events through the API

Write `day6/src/consumer/handler.py` with your assistant (prompt **Part B**). Then:
```bash
python3 day6/tests/run_tests.py                # consumer 14/14, schema 30/30 -> READY TO DEPLOY
git add day6 && git commit -m "m6 lab3: $L consumer 14/14" && git push

# redeploy: your schema becomes the API model, your handler the consumer (about 1 minute)
(cd day6 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L)
python3 day6/scripts/wait_api_model.py         # "API model live after N s": the stage switches to the new deployment

# publish 6 PNRs (1-3 cancellations each) + 1 invalid event, through the API
python3 day6/scripts/publish_events.py --run $L-d6-001 --invalid 1     # HTTP 200 for the valid ones, HTTP 400: 1
sleep 20
python3 day6/scripts/lambda_logs.py 10 | python3 day2/scripts/check_logs.py -          # CONFORMANT
python3 day6/scripts/lambda_logs.py 10 | python3 day6/scripts/check_order.py $L-d6-001 # every PNR in order, OK

# the archive: Firehose buffers up to 60 s, so wait, then read one file
sleep 60; aws s3 ls s3://$B/archive/ --recursive | awk '{print $4}'
aws s3 cp s3://$B/$(aws s3 ls s3://$B/archive/ --recursive | awk '{print $4}' | head -1) - | gunzip | head -2
```

## Lab 4 - a new minor version, the DLQ, the fix, the redrive

```bash
# 1. a producer starts sending schema 1.1 (adds an optional 'channel'); your consumer accepts only 1.0
python3 day6/scripts/publish_events.py --run $L-d6-002 --v11 1        # prints the PNR that got the 1.1 event
for i in 1 2 3 4 5 6; do sleep 30; aws sqs get-queue-attributes --queue-url $DLQ --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text; done   # 0 ... then 1 or more (about 2.5 min; 5 failed attempts first)
python3 day6/scripts/lambda_logs.py 8 | grep -c '"message":"event.unsupported_version"'   # 5: five receives, then the DLQ
python3 day6/scripts/lambda_logs.py 8 | python3 day6/scripts/check_order.py $L-d6-002     # the 1.1 PNR: 02 is missing (rehearsals: 01 -> 03)
python3 day6/scripts/peek_queue.py $DLQ                                                   # group <pnr>, schema 1.1, same cid

# 2. the fix: 1.1 is backward compatible, so accept it (tolerant reader). Root cause first, then redeploy:
(cd day6 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L AcceptedSchemaVersions=1.0,1.1)
aws lambda get-function-configuration --function-name $FN --query Environment.Variables.ACCEPTED_SCHEMA_VERSIONS --output text   # 1.0,1.1

# 3. then the redrive, and the proof
aws sqs start-message-move-task --source-arn $DLQ_ARN --query TaskHandle --output text
sleep 15; aws sqs list-message-move-tasks --source-arn $DLQ_ARN --query 'Results[0].{status:Status,moved:ApproximateNumberOfMessagesMoved}'   # COMPLETED, 1
sleep 15; python3 day6/scripts/lambda_logs.py 15 | python3 day6/scripts/check_order.py $L-d6-002   # rehearsals: 01 -> 03 -> 02 (✗ BROKEN). Yours may differ: explain it from the logs and receive counts
aws sqs get-queue-attributes --queue-url $DLQ --attribute-names ApproximateNumberOfMessages --query Attributes.ApproximateNumberOfMessages --output text   # 0
git add day6 && git commit -m "m6 lab4: $L dlq redriven" && git push
```
The ✗ is the lesson, not a bug in your code: event 03 waited while 02 was retried, then went first once 02 left for the DLQ.
Write down how Module 7 should treat a redriven 02 that is older than 03 (hint: `cancellation_timestamp`).

## Lab 5 - review, then clean up

```bash
cp day6/reviews/m6-review.template.md day6/reviews/m6-review-$L.md
```
Review a neighbour's branch: schema, handler, the Lab 3 and Lab 4 evidence. Then:
```bash
bash day6/scripts/cleanup_day6.sh $L           # Left-overs check prints nothing
git add day6/reviews && git commit -m "m6 lab5: $L review" && git push
```
