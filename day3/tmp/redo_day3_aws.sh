#!/usr/bin/env bash
# Repeat today's (2026-11-26) AWS work in a NEW Pluralsight standard sandbox, learner gg2.
#
# Before running:  aws configure --profile accelya   (new sandbox keys, us-east-1, json)
# Run from the repo root, in Git Bash:   bash day3/tmp/redo_day3_aws.sh
#
# Steps: 1 check credentials  2 build + deploy the Day 1 stack from branch day1-GG (temp copy,
# your current branch is untouched)  3 upload the Day 3 AI file (gg2-d3-001)  4 build the S3 event
# and replay it once (async)  5 re-upload the same file (gg2-d3-003)  6 save the logs, account masked.
set -euo pipefail
export MSYS_NO_PATHCONV=1                      # stop Git Bash rewriting /aws/lambda/... as a Windows path
export PYTHONUTF8=1

REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
FILE=day3/data/ticket_issue_AI_2026-11-25.csv
K=raw/ticket_issue_AI_2026-11-25.csv

echo "== 1 credentials"
aws sts get-caller-identity --profile accelya --query Arn --output text >/dev/null \
  || { echo "Profile 'accelya' not working. Run: aws configure --profile accelya"; exit 1; }

echo "== 2 deploy Day 1 stack from day1-GG"
BUILD=$(mktemp -d)
git archive day1-GG day1 | tar -x -C "$BUILD"
( cd "$BUILD/day1" && sam build >/dev/null && \
  sam deploy --stack-name accelya-m1-gg2 --resolve-s3 --capabilities CAPABILITY_NAMED_IAM \
    --region us-east-1 --profile accelya --parameter-overrides LearnerId=gg2 \
    --no-confirm-changeset --no-fail-on-empty-changeset | tail -2 )
rm -rf "$BUILD"

set +u                                         # env.sh reads $ZSH_VERSION, unset in bash
source day1/scripts/env.sh gg2 >/dev/null     # sets AWS_PROFILE, L, B, LG
set -u
ACCT=$(aws sts get-caller-identity --query Account --output text)
mask() { sed "s/$ACCT/<acct>/g"; }

echo "== 3 upload $FILE (gg2-d3-001)"
aws s3 cp "$FILE" "s3://$B/raw/" --metadata "correlation-id=$L-d3-001" --only-show-errors
aws s3api get-bucket-notification-configuration --bucket "$B" \
  --query "LambdaFunctionConfigurations[0].Filter.Key.FilterRules" --output text
sleep 20

echo "== 4 build the S3 event and replay it once"
python3 day3/scripts/s3_event.py --bucket "$B" --key "$K" > day3/outputs/s3_event.json
aws lambda invoke --function-name "accelya-m1-$L-ingest" --invocation-type Event \
  --payload fileb://day3/outputs/s3_event.json day3/outputs/invoke_event.json --query StatusCode
sleep 20

echo "== 5 re-upload the same file (gg2-d3-003)"
aws s3 cp "$FILE" "s3://$B/raw/" --metadata "correlation-id=$L-d3-003" --only-show-errors
echo "ETag: $(aws s3api head-object --bucket "$B" --key "$K" --query ETag --output text)"
sleep 20

echo "== 6 save logs"
OUT=day3/outputs/d3-ingest-logs-gg2-$(date +%F)-redo.log
aws logs tail "$LG" --since 30m | mask > "$OUT"
echo "file.received lines: $(grep -c '"file.received"' "$OUT")  (expect 3, each record_count 42)"
echo "saved -> $OUT"
echo "NOTE: day3/outputs/s3_event.json contains the account number - do not commit it."
