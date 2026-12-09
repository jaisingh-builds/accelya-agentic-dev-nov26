-- R4: projected settlement per ticket = fare issued minus the APPROVED refund (before any remittance is matched).
-- Only APPROVE moves money. A MANUAL_REVIEW refund stays open: it is shown as awaiting_review and NOT deducted.
-- A NULL fare_issued means the decision has no curated ticket row (the Module 5 job has not seen that ticket): a gap, not a zero.
SELECT d.pnr, d.ticket_number, t.currency AS currency,
       t.fare_amount AS fare_issued,
       d.decision, d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN CAST(d.refund_amount AS DECIMAL(12,2)) ELSE CAST(0 AS DECIMAL(12,2)) END AS refund_approved,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN CAST(d.refund_amount AS DECIMAL(12,2)) ELSE CAST(0 AS DECIMAL(12,2)) END AS awaiting_review,
       t.fare_amount - CASE WHEN d.decision = 'APPROVE' THEN CAST(d.refund_amount AS DECIMAL(12,2)) ELSE CAST(0 AS DECIMAL(12,2)) END AS projected_net
FROM decisions d
LEFT JOIN curated_tickets t
  ON t.ticket_number = d.ticket_number
 AND t.settlement_date >= CAST(date_add('day', -7, current_date) AS VARCHAR)
WHERE d.correlation_id LIKE '{run}-%'
  AND d.ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
ORDER BY d.pnr
