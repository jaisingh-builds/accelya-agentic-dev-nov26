#!/usr/bin/env bash
# End of the course: delete the capstone stack, then the whole estate. Usage: bash day10/scripts/cleanup_day10.sh <learner-id>
# Run it in the terminal where AWS_PROFILE=accelya is set: a new terminal has no profile.
#   1. accelya-m10-<id> (Glue database + tables, Athena workgroup: no data of its own)
#   2. day9/scripts/cleanup_day9.sh: an active incident restored, m9 if you deployed it, then m4, m5 and m8 in parallel
set -uo pipefail
L=${1:?usage: cleanup_day10.sh <learner-id>}
cd "$(dirname "$0")/../.."
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
if aws cloudformation describe-stacks --stack-name "accelya-m10-$L" >/dev/null 2>&1; then
  echo "Deleting stack accelya-m10-$L ..."
  aws cloudformation delete-stack --stack-name "accelya-m10-$L"
  aws cloudformation wait stack-delete-complete --stack-name "accelya-m10-$L" || echo "  m10 delete failed: see its CloudFormation events"
fi
bash day9/scripts/cleanup_day9.sh "$L"
aws cloudformation describe-stacks --stack-name "accelya-m10-$L" --query 'Stacks[0].[StackName,StackStatus]' --output text 2>/dev/null || true
