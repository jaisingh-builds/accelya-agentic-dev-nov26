#!/usr/bin/env bash
# End-of-course cleanup of the whole estate. Usage: bash day9/scripts/cleanup_day9.sh <learner-id>
# 1. any active incident is restored (so nothing outside CloudFormation is left behind)
# 2. the m9 stack (dashboard, alarms, rule, topic policy) goes first: it reads the others
# 3. then m4, m5 and m8 in parallel, each with its own cleanup script (logs in day9/runs/cleanup-*.log)
set -uo pipefail
L=${1:?usage: cleanup_day9.sh <learner-id>}
cd "$(dirname "$0")/../.."
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
mkdir -p day9/runs
[ -f day9/runs/.incident ] && L="$L" python3 day9/scripts/incident.py restore
if aws cloudformation describe-stacks --stack-name "accelya-m9-$L" >/dev/null 2>&1; then
  echo "Deleting stack accelya-m9-$L ..."
  aws cloudformation delete-stack --stack-name "accelya-m9-$L"
  aws cloudformation wait stack-delete-complete --stack-name "accelya-m9-$L" || echo "  m9 delete failed: see its CloudFormation events"
fi
echo "Deleting m4, m5 and m8 in parallel (about 4 minutes) ..."
bash day4/scripts/cleanup_day4.sh "$L" > day9/runs/cleanup-batch.log 2>&1 &
bash day5/scripts/cleanup_day5.sh "$L" > day9/runs/cleanup-container.log 2>&1 &
bash day8/scripts/cleanup_day8.sh "$L" > day9/runs/cleanup-events.log 2>&1 &
wait
T="--cli-read-timeout 15 --cli-connect-timeout 10"
echo "Left-overs check (should print nothing):"
for s in m4 m5 m8 m9; do
  aws cloudformation describe-stacks $T --stack-name "accelya-$s-$L" --query 'Stacks[0].[StackName,StackStatus]' --output text 2>/dev/null || true
done
aws cloudwatch describe-alarms $T --alarm-name-prefix "accelya-m9-${L}-" --query 'MetricAlarms[].AlarmName' --output text || true
aws cloudwatch list-dashboards $T --dashboard-name-prefix "accelya-m9-${L}" --query 'DashboardEntries[].DashboardName' --output text || true
aws events list-rules $T --name-prefix "accelya-m9-${L}-" --query 'Rules[].Name' --output text || true
for f in day9/runs/cleanup-*.log; do sed -n '/Left-overs/,/Done/p' "$f" | grep -v "Left-overs\|Done" || true; done
echo "Done."
