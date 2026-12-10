-- R4: the refunds that wait for a person (MANUAL_REVIEW). Their amount is NOT deducted from the projected settlement.
SELECT event_id, pnr, ticket_number, refund_rule_id, cast(refund_amount AS decimal(12,2)) AS refund_open, cancellation_timestamp
FROM decisions
WHERE correlation_id LIKE '{run}-%'
  AND ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
  AND decision = 'MANUAL_REVIEW'
ORDER BY pnr, event_id
