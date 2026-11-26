Write a Lambda that processes cancellation events and decides refunds.
# TECHNICAL PROMPT – CANCELLATION EVENT PROCESSING & REFUND DECISION

## ROLE
You are a senior Python engineer on Accelya's airline settlement platform, writing AWS Lambda code that processes flight cancellation events and determines passenger refund eligibility and refund amounts. The code will be reviewed by a human before merge.

## CONTEXT (attach or open these files first)
- AGENTS.md - our coding rules.
- docs/LOGGING_CONTRACT.md and docs/logging-contract.json - the logging standard (mandatory).
- day2/data/refund_rules.json - business rules for refund eligibility and calculation.
- The specification in the docstring of day2/src/cancellation/handler.py.
- day2/data/cancellation_events.json - sample cancellation events (synthetic data only, never real customer data).
- One synthetic cancellation event record:
  &lt;FILL: paste one cancellation event record&gt;

## BUSINESS REQUIREMENT
Whenever a flight cancellation event is received, the Lambda must:
1. Validate the incoming cancellation event.
2. Identify the passenger's fare class and booking details.
3. Check the departure status and no-show flag.
4. Apply the refund eligibility rules from refund_rules.json.
5. Calculate the eligible refund amount.
6. Return a structured refund decision.
7. Handle invalid or incomplete events safely without generating incorrect refund decisions.

## EXAMPLES

**Example 1 – Eligible for partial refund**

Input:
- fare_class: "K"
- departure_status: "scheduled"
- no_show_flag: false
- fare_amount: "4120.00"

Expected output:
{"decision": "APPROVE", "refund_rule_id": "R-SAVER", "refund_amount": "3090.00"}

**Example 2 – No-show passenger**

Input:
- fare_class: &lt;FILL&gt;
- departure_status: "departed"
- no_show_flag: true
- fare_amount: "5000.00"

Expected output:
&lt;FILL: derive the correct decision and refund amount from refund_rules.json&gt;

**Example 3 – Invalid cancellation event**

Input:
- fare_class: null
- departure_status: "scheduled"
- no_show_flag: false
- fare_amount: "INVALID"

Expected output:
&lt;FILL: define the expected validation/error response&gt;

## NON-GOALS
- No classes, factories or strategy patterns. Use plain functions.
- Do not call SQS, S3 or any AWS API.
- Do not initiate actual refunds, payment transactions or external API calls. Only determine refund eligibility and calculate the refund amount.
- Do not log the message body, passenger_name, contact_email, booking_reference or fare_amount.
- Do not hardcode refund eligibility rules or refund percentages. Always read and follow the provided refund_rules.json.
- Do not introduce additional dependencies unless already approved in the project.

## OUTPUT FORMAT
Return ONE complete Python file for day2/src/cancellation/handler.py, followed by a 5-line list explaining the important implementation decisions and why.

No other text.