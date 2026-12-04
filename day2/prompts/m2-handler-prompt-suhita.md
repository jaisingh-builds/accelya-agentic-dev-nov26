## ROLE
You are a senior Python engineer on Accelya's airline settlement platform, writing AWS Lambda code that will be reviewed by a human before merge.

## CONTEXT  (attach or open these files first)
- AGENTS.md - our coding rules
- docs/LOGGING_CONTRACT.md and docs/logging-contract.json - the logging standard (mandatory)
- day2/data/refund_rules.json - the business rules
- The spec in the docstring of day2/src/cancellation/handler.py
- One synthetic fixture record (from day2/data/cancellation_events.json, record m-01; personal fields replaced with obvious placeholders):

```json
{
  "messageId": "m-01",
  "receiptHandle": "rh-m-01",
  "eventSource": "aws:sqs",
  "attributes": {"ApproximateReceiveCount": "1"},
  "body": "{\"event_id\": \"evt-1001\", \"event_type\": \"cancellation\", \"pnr\": \"QX7P2L\", \"ticket_number\": \"098-2304511901\", \"airline_code\": \"AI\", \"fare_class\": \"Y\", \"od_pair\": \"BOM-DEL\", \"journey_date\": \"2026-12-05\", \"departure_status\": \"scheduled\", \"no_show_flag\": false, \"fare_amount\": \"8450.00\", \"currency\": \"INR\", \"passenger_name\": \"SYNTHETIC PASSENGER\", \"contact_email\": \"synthetic@example.com\", \"cancellation_timestamp\": \"2026-11-24T04:10:00Z\"}",
  "messageAttributes": {"correlation_id": {"stringValue": "c-91a001", "dataType": "String"}}
}
```

## EXAMPLES
Input: fare_class "K", departure_status "scheduled", no_show_flag false, fare_amount "4120.00"
Output decision: {"decision": "APPROVE", "refund_rule_id": "R-SAVER", "refund_amount": "3090.00"}

Input: fare_class "Y", departure_status "scheduled", no_show_flag true, fare_amount "8450.00"
Output decision: {"decision": "REJECT", "refund_rule_id": "R-NOSHOW", "refund_amount": "0.00"}  (no-show beats the FLEX family - first match wins)

Input: record messageId "m-07" whose body is not valid JSON
Output: no decision for it; {"itemIdentifier": "m-07"} in batchItemFailures; exactly ONE ERROR log record with boundary "sqs->lambda", message_id "m-07", error_type "InvalidCancellation"; every other record in the batch is still decided.

## NON-GOALS
- No classes, factories or strategy patterns. Plain functions.
- Do not call SQS, S3 or any AWS API. Do not send messages anywhere.
- Do not log the message body, passenger_name, contact_email or fare_amount.
- No third-party packages (no Powertools, pydantic or requests) - Python 3.12 standard library only; money via decimal.Decimal, never float.

## OUTPUT FORMAT
Return ONE complete Python file for day2/src/cancellation/handler.py, then a 5-line list of the decisions you made and why. No other text.
