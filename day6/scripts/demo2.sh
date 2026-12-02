#!/usr/bin/env bash
# Demo 2 end to end: publish through the API, check logs, order, correlation, refusals, archive.
# Usage (repo root):  bash day6/scripts/demo2.sh <learner-id> [run-id]
#   run-id defaults to <learner-id>-d6-<HHMMSS> so each run gets fresh event_ids (5-minute dedup window).
# From Windows cmd/PowerShell use day6\scripts\demo2.cmd, which calls this through Git Bash.
[ -z "${1:-}" ] && { echo "usage: bash day6/scripts/demo2.sh <learner-id> [run-id]"; exit 2; }
cd "$(dirname "$0")/../.." || exit 1
export PYTHONIOENCODING=utf-8 MSYS2_ENV_CONV_EXCL=LG      # Git Bash: keep /aws/lambda/... as is, allow ✓ output
source day6/scripts/env.sh "$1" >/dev/null || exit 1
[ -z "${API:-}" ] && { echo "stack $S not deployed (or AWS credentials expired)"; exit 1; }
RUN="${2:-$L-d6-$(date +%H%M%S)}"
LOGS=$(mktemp)
pull_logs() { python3 day6/scripts/lambda_logs.py "$1" > "$LOGS"; }

echo "== 1. publish 6 PNRs + 1 invalid  (run $RUN)"
python3 day6/scripts/publish_events.py --run "$RUN" --invalid 1 | tail -1
echo "   waiting 25 s for the consumer..."; sleep 25
pull_logs 10

echo; echo "== 2. consumer logs vs logging contract"
python3 day2/scripts/check_logs.py - < "$LOGS" | tail -2

echo; echo "== 3. order per PNR"
python3 day6/scripts/check_order.py "$RUN" < "$LOGS"

echo; echo "== 4. correlation path"
grep '"message":"event.accepted"' "$LOGS" | grep "$RUN" | head -1 | grep -o '"correlation_id":"[^"]*"'

echo; echo "== 5. no X-Correlation-Id header, then wrong key"
P="NH$(date +%H%M)"
EV="{\"event_id\":\"evt-$P-01\",\"event_type\":\"cancellation\",\"schema_version\":\"1.0\",\"pnr\":\"$P\",\"ticket_number\":\"098-1234567890\",\"airline_code\":\"AI\",\"fare_class\":\"Y\",\"od_pair\":\"BOM-DEL\",\"journey_date\":\"2026-12-12\",\"departure_status\":\"scheduled\",\"no_show_flag\":false,\"fare_amount\":\"8450.00\",\"currency\":\"INR\",\"cancellation_timestamp\":\"2026-11-30T05:11:00Z\"}"
curl -s -w "  HTTP %{http_code}\n" -X POST "$API" -H "Content-Type: application/json" -H "x-api-key: $KEY" -d "$EV"
curl -s -w "  HTTP %{http_code}\n" -X POST "$API" -H "Content-Type: application/json" -H "x-api-key: wrong" -d "$EV"
echo "   waiting 20 s..."; sleep 20
pull_logs 3
grep "$P" "$LOGS" | grep -o '"correlation_id":"[^"]*"' | head -1 | sed 's/^/   consumer logged /'

echo; echo "== 6. archive (Firehose buffers up to 60 s)"
sleep 20
aws s3 ls "s3://$B/archive/" --recursive | awk '{print "   " $4}'
K=$(aws s3 ls "s3://$B/archive/" --recursive | awk '{print $4}' | tail -1)
# print identifiers only: fare, name and email stay out of the terminal
aws s3 cp "s3://$B/$K" - | gunzip | head -2 | grep -o '"message_id":"[^"]*","correlation_id":"[^"]*"' | sed 's/^/   /'
rm -f "$LOGS"
