#!/usr/bin/env bash
# End-of-day cleanup. Usage: bash day7/scripts/cleanup_day7.sh <learner-id>
# Empties the bucket, deletes the stack (tables, topics, alarms, queues, API, both Firehose streams, the Lambda, its log group go with it), then prints left-overs.
set -euo pipefail
L=${1:?usage: cleanup_day7.sh <learner-id>}
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="accelya-m7-${L}-refund-data-${ACCT}"
STACK="accelya-m7-${L}"
# Firehose may still deliver its buffer (up to 60 s) into the bucket while the stack is deleted, so a first
# attempt can fail on "bucket not empty". The second attempt runs after Firehose is gone.
for attempt in 1 2; do
  if aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
    echo "Emptying s3://${BUCKET} ..."
    aws s3 rm "s3://${BUCKET}" --recursive --quiet
  fi
  aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1 || break
  echo "Deleting stack $STACK (attempt $attempt, about 2 minutes) ..."
  aws cloudformation delete-stack --stack-name "$STACK"
  if aws cloudformation wait stack-delete-complete --stack-name "$STACK" 2>/dev/null; then break; fi
  [ "$attempt" = 2 ] && { echo "Stack delete failed twice: see the CloudFormation events for $STACK"; exit 1; }
  echo "First attempt failed (Firehose delivered late into the bucket); emptying again."
done
echo "Left-overs check (should print nothing):"
T="--cli-read-timeout 15 --cli-connect-timeout 10"
aws s3 ls $T | grep "accelya-m7-${L}-" || true
aws sqs list-queues $T --queue-name-prefix "accelya-m7-${L}-" --query 'QueueUrls' --output text | grep -v None || true
aws logs describe-log-groups $T --log-group-name-prefix "/aws/lambda/accelya-m7-${L}-" --query 'logGroups[].logGroupName' --output text || true
aws logs describe-log-groups $T --log-group-name-prefix "/accelya/m7/${L}/" --query 'logGroups[].logGroupName' --output text || true
aws dynamodb list-tables $T --query "TableNames[?starts_with(@, 'accelya-m7-${L}-')]" --output text || true
aws sns list-topics $T --query "Topics[?contains(TopicArn, ':accelya-m7-${L}-')].TopicArn" --output text || true
aws cloudwatch describe-alarms $T --alarm-name-prefix "accelya-m7-${L}-" --query 'MetricAlarms[].AlarmName' --output text || true
echo "Done."
