-- R4: projected settlement per ticket = fare issued - APPROVED refund.
-- MANUAL_REVIEW refunds stay open (shown, not deducted); REJECT refunds nothing; no decision yet = UNDECIDED.
-- One decision per ticket: a duplicate/re-emitted record for the same event_id carries the same stored decision.
WITH issued AS (
  SELECT pnr, ticket_number, fare_class, currency, fare_amount, settlement_date
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
),
decided AS (
  SELECT ticket_number,
         arbitrary(event_id)                               AS event_id,
         arbitrary(decision)                               AS decision,
         arbitrary(refund_rule_id)                         AS refund_rule_id,
         arbitrary(CAST(refund_amount AS DECIMAL(12,2)))   AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY 1
)
SELECT i.settlement_date,
       i.pnr,
       i.ticket_number,
       i.fare_class,
       i.currency,
       i.fare_amount,
       coalesce(d.decision, 'UNDECIDED')                                                   AS decision,
       d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END       AS approved_refund,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS open_review_refund,
       i.fare_amount
         - CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END  AS projected_net
FROM issued i
LEFT JOIN decided d ON d.ticket_number = i.ticket_number
ORDER BY i.pnr, i.ticket_number
