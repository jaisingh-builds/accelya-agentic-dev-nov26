#!/usr/bin/env bash
# End-of-day cleanup. Usage: bash day1/scripts/cleanup_day1.sh <learner-id>
set -euo pipefail
L=${1:?usage: cleanup_day1.sh <learner-id>}
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
[ -n "${AWS_PROFILE:-}" ] || { aws configure list-profiles 2>/dev/null | grep -qx accelya && export AWS_PROFILE=accelya; }
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="accelya-m1-${L}-${ACCT}"

echo "Emptying s3://${BUCKET} ..."
aws s3 rm "s3://${BUCKET}" --recursive || true

# Landing bucket is versioned: delete every object version and delete marker,
# otherwise CloudFormation cannot delete the bucket.
LANDING="accelya-m1-${L}-landing-${ACCT}"
if aws s3api head-bucket --bucket "$LANDING" >/dev/null 2>&1; then
  echo "Emptying s3://${LANDING} (all versions) ..."
  while :; do
    BATCH=$(aws s3api list-object-versions --bucket "$LANDING" --max-items 1000 --output json \
      --query '{Objects: [Versions, DeleteMarkers][].{Key:Key,VersionId:VersionId}}')
    echo "$BATCH" | grep -q '"Key"' || break
    aws s3api delete-objects --bucket "$LANDING" --delete "$BATCH" >/dev/null
  done
fi

for STACK in "accelya-m1-${L}" "accelya-m1-${L}-dup"; do
  if aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1; then
    echo "Deleting stack $STACK ..."
    sam delete --stack-name "$STACK" --no-prompts --region "$AWS_DEFAULT_REGION"
  fi
done

echo "Left-overs check (should print nothing):"
aws lambda list-functions --query "Functions[?starts_with(FunctionName,'accelya-m1-${L}')].FunctionName" --output text
aws s3 ls | grep "accelya-m1-${L}" || true
echo "Done."
