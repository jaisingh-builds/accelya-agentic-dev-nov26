#!/usr/bin/env bash
# Lab 4 steps 3-5 (day4/LABS.md), run from the repo root. Prints the logs for each step.
# Step 6 (retention edit + redeploy) and cleanup are NOT run here.
cd "$(dirname "$0")/../.."
export MSYS_NO_PATHCONV=1                      # stop Git Bash rewriting /aws/lambda/... into a Windows path
PY=.venv/Scripts/python.exe
source day4/scripts/env.sh pravin || exit 1
if [[ "$B" == *"<acct>"* ]]; then echo "AWS profile 'accelya' is not working: run aws configure --profile accelya"; exit 1; fi

msgs() {  # level + message + record_count for one correlation id
  grep "$1" | grep -o '"level":"[A-Z]*"\|"correlation_id":"[^"]*"\|"message":"[a-z_.]*"\|"record_count":[0-9]*\|"error_code":"[^"]*"' \
    | tr '\n' ' ' | sed 's/"level"/\n  "level"/g'; echo
}

echo; echo "===== STEP 3: logs for $L-d4-001 - contract check and line count (expect 7 lines, CONFORMANT, then 7)"
aws logs tail "$LG" --since 30m --format short > /tmp/d4.log
grep -o '{.*}' /tmp/d4.log | grep "$L-d4-001" | $PY day2/scripts/check_logs.py -
echo "lines with $L-d4-001: $(grep "$L-d4-001" /tmp/d4.log | grep -c '"message"')"
msgs "$L-d4-001" < /tmp/d4.log

echo; echo "===== STEP 4: same file again as $L-d4-002 (expect file.already_processed, nothing written)"
before=$(aws s3 ls "s3://$B/" --recursive | grep -vc ' raw/')
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv "s3://$B/raw/" --metadata correlation-id=$L-d4-002 --no-progress
echo "waiting 25s for the Lambda..."; sleep 25
aws logs tail "$LG" --since 15m --format short | msgs "$L-d4-002"
after=$(aws s3 ls "s3://$B/" --recursive | grep -vc ' raw/')
echo "output objects before/after: $before / $after"

echo; echo "===== STEP 5: resend with NO metadata and a wrong header (expect m4-... id, metadata.missing, quarantine/schema/)"
aws s3 cp day3/data/ticket_issue_AI_2026-11-25_resend.csv "s3://$B/raw/" --no-progress
echo "waiting 25s for the Lambda..."; sleep 25
aws logs tail "$LG" --since 15m --format short | grep 'ticket_issue_AI_2026-11-25_resend\|metadata.missing' | msgs '"correlation_id":"m4-'
aws s3 ls "s3://$B/quarantine/schema/" --recursive | awk '{print "  " $4}'

echo; echo "Done. Step 6 (RetentionInDays: 14 + redeploy) and cleanup_day4.sh were NOT run."
