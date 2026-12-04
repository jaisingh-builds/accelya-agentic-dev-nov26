# Day 9 shell setup. Run from the repo root in every new terminal:
#     source day9/scripts/env.sh <your-id>
# One name per resource of the WHOLE estate, so nothing collides:
#   batch (Day 4)      S4 B4 FN4 LG4 DLQ4
#   container (Day 5)  S5 B5 CL5 TD5 LG5 SUBNET5 SG5
#   events + model (Day 8, the names Day 8's scripts use)  API KEY Q DLQ INBOX OPS B FN LG IDEM TICKETS EP MV
#   observability (Day 9)  S9 DASH TOPIC
. day1/scripts/env.sh "$1" >/dev/null || return 1 2>/dev/null
_out() { aws cloudformation describe-stacks --stack-name "$1" --query "Stacks[0].Outputs[?OutputKey=='$2'].OutputValue" --output text 2>/dev/null; }
export S4="accelya-m4-${L}" S5="accelya-m5-${L}" S8="accelya-m8-${L}" S9="accelya-m9-${L}"
export B4="accelya-m4-${L}-${ACCT}" FN4="accelya-m4-${L}-processor"
export LG4="/aws/lambda/accelya-m4-${L}-processor" DLQ4="accelya-m4-${L}-processor-dlq"
export B5="accelya-m5-${L}-${ACCT}" CL5="accelya-m5-${L}" TD5="accelya-m5-${L}-enrich" LG5="/ecs/accelya-m5-${L}-enrich"
export SUBNET5=$(_out "$S5" SubnetId) SG5=$(_out "$S5" SecurityGroupId)
export S="$S8" API=$(_out "$S8" ApiUrl) Q=$(_out "$S8" QueueUrl) DLQ=$(_out "$S8" DlqUrl)
export B=$(_out "$S8" BucketName) FN=$(_out "$S8" FunctionName) LG=$(_out "$S8" LogGroup)
export IDEM=$(_out "$S8" IdempotencyTable) TICKETS=$(_out "$S8" TicketTable) INBOX=$(_out "$S8" ReviewInboxUrl) OPS=$(_out "$S8" OpsInboxUrl)
export EP=$(_out "$S8" EndpointName) MV=$(_out "$S8" ModelVersion)
_kid=$(_out "$S8" ApiKeyId)
export KEY=$([ -n "$_kid" ] && aws apigateway get-api-key --api-key "$_kid" --include-value --query value --output text 2>/dev/null)
export DASH="accelya-m9-${L}" TOPIC="arn:aws:sns:${AWS_DEFAULT_REGION}:${ACCT}:accelya-m8-${L}-ops-alerts"
unset -f _out; unset _kid
echo "profile=${AWS_PROFILE:-default}  region=$AWS_DEFAULT_REGION  L=$L"
echo "batch:     $S4  FN4=$FN4  B4=$B4"
echo "container: $S5  CL5=$CL5  TD5=$TD5  SUBNET5=${SUBNET5:-<not deployed>}"
echo "events:    $S8  API=${API:-<not deployed>}  FN=$FN  EP=${EP:-<not deployed>}  MV=$MV"
echo "ops:       $S9  DASH=$DASH  OPS=…/$(basename "${OPS:-none}")"
