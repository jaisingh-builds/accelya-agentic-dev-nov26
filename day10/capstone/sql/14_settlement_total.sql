-- R4: Grand total settlement for the run.
-- Shows: total fare issued, total approved refund, net settlement, open reviews.
-- {run} is replaced by athena10.py with the actual run id.

SELECT
    ct.currency,
    COUNT(DISTINCT ct.ticket_number)                            AS tickets_in_run,
    SUM(ct.fare_amount)                                         AS total_fare_issued,
    SUM(CASE WHEN d.decision = 'APPROVE'
             THEN CAST(d.refund_amount AS DECIMAL(12,2))
             ELSE CAST('0.00' AS DECIMAL(12,2)) END)            AS total_approved_refund,
    SUM(ct.fare_amount)
    - SUM(CASE WHEN d.decision = 'APPROVE'
               THEN CAST(d.refund_amount AS DECIMAL(12,2))
               ELSE CAST('0.00' AS DECIMAL(12,2)) END)          AS projected_net_settlement,
    COUNT(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN 1 END)   AS open_reviews_count,
    COUNT(CASE WHEN d.decision = 'APPROVE'       THEN 1 END)   AS approved_count,
    COUNT(CASE WHEN d.decision = 'REJECT'        THEN 1 END)   AS rejected_count
FROM curated_tickets ct
JOIN decisions d
    ON ct.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
GROUP BY ct.currency
ORDER BY ct.currency
