#!/usr/bin/env bash
# End-of-day cleanup. Usage: bash day8/scripts/cleanup_day8.sh <learner-id>
# Empties the bucket (model artefact included), deletes the stack: the SageMaker endpoint, its config and model, the
# tables, topics, alarms, queues, API, the three Firehose streams, the Lambda and its log group, and the endpoint's
# log group (SageMaker creates that one itself). Then prints left-overs.
# The endpoint costs nothing while idle (serverless), but the sandbox allows ONE endpoint: delete it before Day 9.
set -euo pipefail
L=${1:?usage: cleanup_day8.sh <learner-id>}
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="accelya-m8-${L}-refund-data-${ACCT}"
STACK="accelya-m8-${L}"
# Firehose may still deliver its buffer (up to 60 s) into the bucket while the stack is deleted, so a first
# attempt can fail on "bucket not empty". The second attempt runs after Firehose is gone.
for attempt in 1 2; do
  if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
    echo "Emptying s3://${BUCKET} ..."
    aws s3 rm "s3://${BUCKET}" --recursive --quiet
  fi
  aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1 || break
  echo "Deleting stack $STACK (attempt $attempt, about 3 minutes: the endpoint goes too) ..."
  aws cloudformation delete-stack --stack-name "$STACK"
  if aws cloudformation wait stack-delete-complete --stack-name "$STACK" 2>/dev/null; then break; fi
  [ "$attempt" = 2 ] && { echo "Stack delete failed twice: see the CloudFormation events for $STACK"; exit 1; }
  echo "First attempt failed (Firehose delivered late into the bucket); emptying again."
done
# SageMaker writes the endpoint's container logs to a log group it creates itself (never expires): not in the stack
aws logs delete-log-group --log-group-name "/aws/sagemaker/Endpoints/accelya-m8-${L}-refund-risk" 2>/dev/null || true
echo "Left-overs check (should print nothing):"
T="--cli-read-timeout 15 --cli-connect-timeout 10"
aws s3 ls $T | grep "accelya-m8-${L}-" || true
aws sqs list-queues $T --queue-name-prefix "accelya-m8-${L}-" --query 'QueueUrls' --output text | grep -v None || true
aws logs describe-log-groups $T --log-group-name-prefix "/aws/lambda/accelya-m8-${L}-" --query 'logGroups[].logGroupName' --output text || true
aws logs describe-log-groups $T --log-group-name-prefix "/aws/sagemaker/Endpoints/accelya-m8-${L}-" --query 'logGroups[].logGroupName' --output text || true
aws dynamodb list-tables $T --query "TableNames[?starts_with(@, 'accelya-m8-${L}-')]" --output text || true
aws sns list-topics $T --query "Topics[?contains(TopicArn, ':accelya-m8-${L}-')].TopicArn" --output text || true
aws cloudwatch describe-alarms $T --alarm-name-prefix "accelya-m8-${L}-" --query 'MetricAlarms[].AlarmName' --output text || true
aws sagemaker list-endpoints $T --name-contains "accelya-m8-${L}-" --query 'Endpoints[].EndpointName' --output text || true
echo "Done."
