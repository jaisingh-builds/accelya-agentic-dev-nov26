# Day 7 shell setup. Run from the repo root in every new terminal:
#     source day7/scripts/env.sh <your-id>
# Reuses Day 1's setup (profile, region, L, F, ACCT), then reads the Day 7 stack's outputs (empty before the deploy).
. day1/scripts/env.sh "$1" >/dev/null || return 1 2>/dev/null
export S="accelya-m7-${L}"
_out() { aws cloudformation describe-stacks --stack-name "$S" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }
export API=$(_out ApiUrl) Q=$(_out QueueUrl) DLQ=$(_out DlqUrl) DLQ_ARN=$(_out DlqArn)
export B=$(_out BucketName) FN=$(_out FunctionName) LG=$(_out LogGroup) OBS=$(_out ObsLogGroup)
# Git Bash / MSYS2 (UCRT64) rewrite env values that start with "/" when they start a Windows program, so python.exe
# would see LG="C:/msys64/aws/lambda/..." and CloudWatch rejects it. Log group names are not paths: exclude them.
export MSYS2_ENV_CONV_EXCL="LG;OBS${MSYS2_ENV_CONV_EXCL:+;$MSYS2_ENV_CONV_EXCL}"
export IDEM=$(_out IdempotencyTable) TICKETS=$(_out TicketTable) INBOX=$(_out ReviewInboxUrl) OPS=$(_out OpsInboxUrl)
export ALARM=$(_out DlqAlarmName)
_kid=$(_out ApiKeyId)
export KEY=$([ -n "$_kid" ] && aws apigateway get-api-key --api-key "$_kid" --include-value --query value --output text 2>/dev/null)
unset -f _out; unset _kid
echo "profile=${AWS_PROFILE:-default}  region=$AWS_DEFAULT_REGION  L=$L  S=$S"
if [ -n "$Q" ]; then
  echo "API=$API  KEY=<set>"
  echo "Q=…/$(basename "$Q")  DLQ=…/$(basename "$DLQ")  INBOX=…/$(basename "$INBOX")  OPS=…/$(basename "$OPS")"
  echo "IDEM=$IDEM  TICKETS=$TICKETS  B=$B  FN=$FN  ALARM=$ALARM  OBS=$OBS"
else
  echo "stack $S not deployed yet: deploy (Lab 0), then source this again"
fi
