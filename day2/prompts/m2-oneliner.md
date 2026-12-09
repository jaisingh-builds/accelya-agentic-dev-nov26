## ROLE
You are a senior engineer for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: <e.g. 2,000 cancellations/day, peaks of 50/minute after a flight disruption>
Refund rule:
Approve- if departure date is more than 3 days from now
Reject- if departure date is less than 3 days from now
Manual Review- if departure date is exactly 3 days from now

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
<FILL: one non-goal of your own>

## OUTPUT FORMAT
Generate JSON which contains pnr,departure_date,refund_decision,refund_amount
