## ROLE
You are a senior Python engineer on Accelya's airline settlement platform, writing AWS Lambda code (Python 3.12) that will be reviewed by a human before merge. You favour small, readable functions and exact money handling.

## CONTEXT  (attach or open these files first)
- AGENTS.md - our coding rules
- docs/LOGGING_CONTRACT.md and docs/logging-contract.json - the logging standard (mandatory)
- day2/data/refund_rules.json - the business rules, WITH THE CHANGES in RULE CHANGES below
- The spec in the docstring of day2/src/cancellation/handler.py
- One synthetic fixture record (from day2/data/cancellation_events.json - synthetic data only, never real customer data):

```json
{
  "messageId": "m-03",
  "receiptHandle": "rh-m-03",
  "eventSource": "aws:sqs",
  "eventSourceARN": "arn:aws:sqs:us-east-1:111122223333:accelya-m2-cancellations",
  "attributes": {"ApproximateReceiveCount": "1", "SentTimestamp": "1795468200000"},
  "body": "{\"event_id\": \"evt-1003\", \"event_type\": \"cancellation\", \"pnr\": \"ZT9W3E\", \"ticket_number\": \"125-7712003303\", \"airline_code\": \"BA\", \"fare_class\": \"L\", \"od_pair\": \"BOM-LHR\", \"journey_date\": \"2026-12-05\", \"departure_status\": \"scheduled\", \"no_show_flag\": true, \"fare_amount\": \"52310.00\", \"currency\": \"INR\", \"passenger_name\": \"Sara Thomas\", \"contact_email\": \"sara.t@example.com\", \"cancellation_timestamp\": \"2026-11-24T04:10:00Z\"}",
  "messageAttributes": {"correlation_id": {"stringValue": "c-91a003", "dataType": "String"}}
}
```

## RULE CHANGES  (these override refund_rules.json and the docstring)
- NEW R-AIRLINE-DISRUPTION: departure_status is "cancelled", "delayed" or "rescheduled" (the airline caused it) -> APPROVE 100%, whatever the fare class or no_show_flag.
- CHANGED R-NOSHOW: no_show_flag true -> APPROVE 70% (was REJECT 0%).
- Evaluation order, first match wins: R-AIRLINE-DISRUPTION, R-NOSHOW, R-DEPARTED, fare family (FLEX/BUSINESS 100%, SAVER 75%), else R-UNKNOWN (MANUAL_REVIEW 0%).
- Put all refund percentages in one dict at the top of the file, so a reviewer sees every rate in one place.

## EXAMPLES
Example 1 - saver fare:
Input: fare_class "K", departure_status "scheduled", no_show_flag false, fare_amount "4120.00"
Output decision: {"decision": "APPROVE", "refund_rule_id": "R-SAVER", "refund_amount": "3090.00"}

Example 2 - no-show (70%):
Input: fare_class "K", departure_status "scheduled", no_show_flag true, fare_amount "4120.00"
Output decision: {"decision": "APPROVE", "refund_rule_id": "R-NOSHOW", "refund_amount": "2884.00"}

Example 3 - airline disruption beats no-show (100%):
Input: fare_class "L", departure_status "cancelled", no_show_flag true, fare_amount "52310.00"
Output decision: {"decision": "APPROVE", "refund_rule_id": "R-AIRLINE-DISRUPTION", "refund_amount": "52310.00"}

Example 4 - malformed body (fixture m-07):
Input: body is not valid JSON
Output: no decision; {"itemIdentifier": "m-07"} in batchItemFailures, and ONE ERROR log line with error_type "InvalidCancellation"

## NON-GOALS
- No classes, factories or strategy patterns. Plain functions.
- Do not call SQS, S3 or any AWS API. Do not send messages anywhere.
- Do not log the message body, passenger_name, contact_email or fare_amount.
- Do not edit refund_rules.json, the tests or any file other than handler.py. Do not commit or push.
- No new decision values: use only APPROVE, REJECT, MANUAL_REVIEW. A record missing a required field is a batch item failure (as the spec says), not a decision.

## OUTPUT FORMAT
Return ONE complete Python file for day2/src/cancellation/handler.py, then a 5-line list of the decisions you made and why. No other text.
