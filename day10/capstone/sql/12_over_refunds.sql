-- R3: Confirm zero over-refunds for this run.
-- An over-refund means refund_amount > fare_amount — should NEVER happen.
-- Healthy output: 0 rows returned.
-- {run} is replaced by athena10.py with the actual run id.

SELECT
    d.event_id,
    d.pnr,
    d.ticket_number,
    CAST(d.refund_amount AS DECIMAL(12,2))  AS refund_amount,
    ct.fare_amount                           AS original_fare,
    d.currency,
    d.decision,
    d.refund_rule_id
FROM decisions d
JOIN curated_tickets ct
    ON d.ticket_number = ct.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision = 'APPROVE'
  AND CAST(d.refund_amount AS DECIMAL(12,2)) > ct.fare_amount
ORDER BY d.pnr
