-- R3: no refund above the fare. Expect 0 rows.
-- The fare is what Module 5 curated for THIS run's ticket-issue file (the money owed), not the event's own copy.
-- A decision with no issued ticket in this run is listed too (fare_amount NULL): nothing to settle it against.
WITH issued AS (
  SELECT ticket_number, fare_amount, currency
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
)
SELECT d.event_id,
       d.ticket_number,
       d.decision,
       d.refund_rule_id,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount,
       i.fare_amount,
       d.currency
FROM decisions d
LEFT JOIN issued i ON i.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}-%'
  AND (i.fare_amount IS NULL
       OR CAST(d.refund_amount AS DECIMAL(12,2)) > i.fare_amount
       OR d.currency <> i.currency)
ORDER BY d.event_id
