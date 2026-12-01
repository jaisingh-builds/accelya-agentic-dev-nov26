#!/usr/bin/env bash
# Verify Day 5 Lab 3 (deployed + ran + correct output) with PASS/FAIL per check.
# Usage (Git Bash, repo root):   bash day5/tmp/verify_lab3.sh <learner-id> [run-suffix]
#   e.g.  bash day5/tmp/verify_lab3.sh gg5           # checks correlation id gg5-d5-001
#         bash day5/tmp/verify_lab3.sh gg5 d5-002    # checks gg5-d5-002
# Needs: AWS_PROFILE for the standard sandbox (default: accelya). Changes nothing in AWS (read-only calls).
export AWS_PROFILE=${AWS_PROFILE:-accelya} MSYS_NO_PATHCONV=1 PYTHONUTF8=1
ID=${1:?usage: bash day5/tmp/verify_lab3.sh <learner-id> [run-suffix]}
RUN=${2:-d5-001}
cd "$(git rev-parse --show-toplevel)" || exit 2
source day5/scripts/env.sh "$ID" >/dev/null
PY=python; [ -x .venv/Scripts/python.exe ] && PY=.venv/Scripts/python.exe
CID="$L-$RUN"
pass=0; fail=0
check() {  # check "<name>" "<expected>" "<actual>"
  if [ "$2" = "$3" ]; then pass=$((pass+1)); printf "  PASS  %-44s %s\n" "$1" "$3"
  else fail=$((fail+1)); printf "  FAIL  %-44s expected [%s] got [%s]\n" "$1" "$2" "$3"; fi
}

echo "Lab 3 verification  learner=$L  run=$CID  stack=$S"
aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1 \
  || { echo "  FAIL  AWS credentials: run aws configure --profile $AWS_PROFILE"; exit 1; }

# 1 deployed
check "stack status" "CREATE_COMPLETE" \
  "$(aws cloudformation describe-stacks --stack-name "$S" --query 'Stacks[0].StackStatus' --output text 2>/dev/null | sed 's/UPDATE_COMPLETE/CREATE_COMPLETE/')"
check "image v1 in ECR" "v1" \
  "$(aws ecr describe-images --repository-name "$REPO" --image-ids imageTag=v1 --query 'imageDetails[0].imageTags[0]' --output text 2>/dev/null)"
check "task definition active" "ACTIVE" \
  "$(aws ecs describe-task-definition --task-definition "$TD" --query 'taskDefinition.status' --output text 2>/dev/null)"

# 2 input
check "validated input files" "21" "$(aws s3 ls "s3://$B/validated/" --recursive 2>/dev/null | wc -l | tr -d ' ')"

# 3 the run (latest log stream that carries this run's correlation id)
STREAM=""
for s in $(aws logs describe-log-streams --log-group-name "$LG" --order-by LastEventTime --descending \
             --max-items 10 --query 'logStreams[].logStreamName' --output text 2>/dev/null); do
  if aws logs get-log-events --log-group-name "$LG" --log-stream-name "$s" --limit 5 --start-from-head \
       --query 'events[].message' --output text 2>/dev/null | grep -q "$CID"; then STREAM=$s; break; fi
done
TASK=${STREAM##*/}
check "run found in logs ($CID)" "yes" "$([ -n "$TASK" ] && echo yes || echo no)"
if [ -n "$TASK" ]; then
  LOGS=$($PY day5/scripts/task_logs.py "$TASK")
  check "logging contract" "CONFORMANT" "$(echo "$LOGS" | $PY day2/scripts/check_logs.py - | tail -1 | tr -d ' ')"
  check "lines with $CID" "30" "$(echo "$LOGS" | grep -c "$CID")"
  check "job.finished logged" "1" "$(echo "$LOGS" | grep -c '"message": *"job.finished"')"
  EXIT=$(aws ecs describe-tasks --cluster "$CL" --tasks "$TASK" --query 'tasks[0].containers[0].exitCode' --output text 2>/dev/null)
  if [ -n "$EXIT" ] && [ "$EXIT" != "None" ]; then check "task exit code" "0" "$EXIT"
  else echo "  INFO  task exit code                            no longer in ECS (kept ~1 h); job.finished above is the proof"; fi
fi

# 4 output
check "Parquet partitions" "7" "$(aws s3 ls "s3://$B/curated/ticket_issue/" --recursive 2>/dev/null | grep -c '\.parquet$')"
M=$(aws s3 cp "s3://$B/manifests/curated/ticket_issue.manifest.json" - 2>/dev/null \
    | $PY -c "import json,sys; m=json.load(sys.stdin); print(m['rows_in'], m['rows_out'], m['balanced'], len(m['partitions']))" 2>/dev/null)
check "manifest rows_in rows_out balanced parts" "606 606 True 7" "$M"

echo
echo "Lab 3: $pass passed, $fail failed  ->  $([ $fail -eq 0 ] && echo 'COMPLETE AND DEPLOYED' || echo 'NOT COMPLETE: fix the FAIL lines')"
[ $fail -eq 0 ]
