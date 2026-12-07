-- R4: Projected settlement per ticket (fare_issued - approved_refund = net).
-- MANUAL_REVIEW refunds stay open (refund counted as 0.00 until human approves).
-- {run} is replaced by athena10.py with the actual run id.

SELECT
    ct.pnr,
    ct.ticket_number,
    ct.airline_code,
    ct.fare_class,
    ct.fare_amount                                          AS fare_issued,
    d.decision,
    d.refund_rule_id,
    CASE
        WHEN d.decision = 'APPROVE'
        THEN CAST(d.refund_amount AS DECIMAL(12,2))
        ELSE CAST('0.00' AS DECIMAL(12,2))
    END                                                     AS approved_refund,
    ct.fare_amount - CASE
        WHEN d.decision = 'APPROVE'
        THEN CAST(d.refund_amount AS DECIMAL(12,2))
        ELSE CAST('0.00' AS DECIMAL(12,2))
    END                                                     AS projected_net_settlement,
    ct.currency,
    d.correlation_id
FROM curated_tickets ct
JOIN decisions d
    ON ct.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
ORDER BY ct.pnr, ct.ticket_number
