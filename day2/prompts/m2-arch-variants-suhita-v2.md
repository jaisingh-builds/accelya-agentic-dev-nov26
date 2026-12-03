## ROLE
You are a senior AWS architect for Accelya's airline settlement platform (region us-east-1).

## CONTEXT
Business flow: a passenger or agent cancels a ticket. The cancellation event (pnr, ticket_number, fare_class,
departure_status, no_show_flag, fare_amount) must get a refund decision (APPROVE / REJECT / MANUAL_REVIEW)
and the settlement team must see every decision.
Volume: 2,000 cancellations/day on average, with bursts of up to 50/minute for about 30 minutes after a flight disruption; no event may be lost during a burst.
Ordering: Yes - order matters per PNR (a re-booking or second cancellation for the same PNR must not be decided before the earlier event); no ordering is needed across different PNRs.
Entry point: the producer already publishes each event to SQS; no public API is needed.

## EXAMPLES
One event: {"event_id": "evt-1002", "pnr": "LM4K8D", "fare_class": "K", "departure_status": "scheduled",
"no_show_flag": false, "fare_amount": "4120.00"}  ->  APPROVE, R-SAVER, refund 3090.00

## MUST (from the review of the previous answer)
- Where ordering is needed, use ONE SQS FIFO queue with MessageGroupId = pnr and MessageDeduplicationId = event_id - never a queue per PNR.
- Lambda SQS event source mapping with ReportBatchItemFailures; on FIFO, stop at the first failure and return it and every later messageId. Say what a DLQ move does to per-PNR order.
- Settlement output is exactly-once per event_id (write by key, never append duplicates).
- correlation_id travels in SQS messageAttributes (minted only if absent) and is logged on every line.
- Every IAM statement scoped to a named resource ARN; no wildcards.

## NON-GOALS
- No Kinesis, no MSK, no EC2 or servers to patch.
- Never log passenger names, emails or fare amounts.
- No Step Functions today - keep each option to queues, Lambda and a data store.
- No API Gateway.

## OUTPUT FORMAT
Exactly THREE architecture options. For each: a one-line summary, the services in order, the six
service-boundary answers for every hop, two risks, and a rough cost driver. End with a comparison table.
Max 600 words in total. Use tables only - no example payloads, no prose paragraphs.
