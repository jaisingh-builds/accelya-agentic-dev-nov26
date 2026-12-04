#!/usr/bin/env bash
# Lab 4: prove BOTH scoped log permissions of the batch processor after the IAM fix:
#   logs:CreateLogStream  -> a log stream CREATED after the fix
#   logs:PutLogEvents     -> this check's own line inside that stream
#   bash day9/scripts/new_stream_check.sh      (after source day9/scripts/env.sh <your-id>)
# A warm Lambda keeps writing to its old stream, so the script first forces a new execution environment by changing
# the function's Description (harmless drift: a label only).
: "${FN4:?source day9/scripts/env.sh <your-id> first}"
since=$(( $(date +%s) * 1000 ))
cid="$L-iamcheck-$(date +%s)"
aws lambda update-function-configuration --function-name "$FN4" --description "iam check $(date -u +%H:%M:%SZ)" \
    --query LastUpdateStatus --output text >/dev/null || exit 1
aws lambda wait function-updated-v2 --function-name "$FN4" || exit 1
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv "s3://$B4/raw/ticket_issue_AI_2026-11-25.csv" \
    --metadata "correlation-id=$cid" --only-show-errors || exit 1
echo "uploaded with correlation_id $cid; waiting for its log line (up to 90 s) ..."
st=None
for i in $(seq 1 9); do
  sleep 10
  st=$(aws logs filter-log-events --log-group-name "$LG4" --start-time "$since" --filter-pattern "\"$cid\"" \
       --query 'events[0].logStreamName' --output text 2>/dev/null)
  [ -n "$st" ] && [ "$st" != None ] && break
done
if [ -z "$st" ] || [ "$st" = None ]; then
  echo "FAIL: no line with $cid in $LG4: PutLogEvents (or CreateLogStream) is denied, or the upload wasn't processed"; exit 1
fi
ct=$(aws logs describe-log-streams --log-group-name "$LG4" --log-stream-name-prefix "$st" \
     --query 'logStreams[0].creationTime' --output text)
if [ "$ct" -ge "$since" ]; then
  echo "OK: NEW stream $st created after the fix ($(( (ct - since) / 1000 )) s later), and the line is in it: both actions proven"
else
  echo "NOT PROVEN: the line went to an older stream $st. Run the script again (it forces a new environment)."; exit 1
fi
