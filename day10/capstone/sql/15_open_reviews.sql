-- R4 + Row 11 (HITL): List every MANUAL_REVIEW decision for this run.
-- Each row must reach a human via inbox.py (Day 8 HITL path).
-- {run} is replaced by athena10.py with the actual run id.

SELECT
    d.pnr,
    d.ticket_number,
    d.decision,
    d.refund_rule_id,
    CAST(d.refund_amount AS DECIMAL(12,2))  AS refund_amount,
    d.currency,
    ct.fare_amount                           AS original_fare,
    d.correlation_id,
    d.cancellation_timestamp
FROM decisions d
LEFT JOIN curated_tickets ct
    ON d.ticket_number = ct.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision = 'MANUAL_REVIEW'
ORDER BY d.pnr, d.ticket_number
