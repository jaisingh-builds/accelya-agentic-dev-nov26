# Day 6 shell setup. Run from the repo root in every new terminal:
#     source day6/scripts/env.sh <your-id>
# Reuses Day 1's setup (profile, region, L, F, ACCT), then reads the Day 6 stack's outputs (empty before the deploy).
. day1/scripts/env.sh "$1" >/dev/null || return 1 2>/dev/null
# dheeraj: Day 1's setup picks 'accelya' (expired); use the AI sandbox profile and re-read the account.
export AWS_PROFILE="${D6_PROFILE:-accelya-ai}"
export MSYS_NO_PATHCONV=1 PYTHONUTF8=1      # Git Bash: keep /aws/... paths, print UTF-8
ACCT=$(aws sts get-caller-identity --query Account --output text 2>/dev/null) || ACCT="<acct>"
export ACCT
export S="accelya-m6-${L}"
_out() { aws cloudformation describe-stacks --stack-name "$S" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null; }
export API=$(_out ApiUrl) Q=$(_out QueueUrl) DLQ=$(_out DlqUrl) DLQ_ARN=$(_out DlqArn)
export SQ=$(_out ScratchUrl) SDLQ=$(_out ScratchDlqUrl) SDLQ_ARN=$(_out ScratchDlqArn) SFIFO=$(_out ScratchFifoUrl)
export B=$(_out BucketName) FN=$(_out FunctionName) LG=$(_out LogGroup)
_kid=$(_out ApiKeyId)
export KEY=$([ -n "$_kid" ] && aws apigateway get-api-key --api-key "$_kid" --include-value --query value --output text 2>/dev/null)
unset -f _out; unset _kid
echo "profile=${AWS_PROFILE:-default}  region=$AWS_DEFAULT_REGION  L=$L  S=$S"
if [ -n "$Q" ]; then
  echo "API=$API  KEY=<set>"
  echo "Q=…/$(basename "$Q")  DLQ=…/$(basename "$DLQ")"
  echo "SQ=…/$(basename "$SQ")  SDLQ=…/$(basename "$SDLQ")  SFIFO=…/$(basename "$SFIFO")"
  echo "B=$B  FN=$FN"
else
  echo "stack $S not deployed yet: deploy (Lab 1), then source this again"
fi
