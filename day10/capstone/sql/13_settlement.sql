-- R4: projected settlement per ticket = fare issued - approved refund.
-- MANUAL_REVIEW refunds are NOT deducted: they stay open (refund_awaiting_review) until a human decides.
-- REJECT = no refund. No decision = not cancelled, the fare settles in full.
-- Projected only: no remittance has been matched (scope gap, see the backlog).
WITH t AS (
  SELECT pnr, ticket_number, fare_class, settlement_date, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI' AND strpos(source_key, '_{run}.csv') > 0
),
d AS (
  SELECT ticket_number, decision, refund_rule_id,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY ticket_number ORDER BY cancellation_timestamp DESC, decision_id DESC) AS rn
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND ticket_number IN (SELECT ticket_number FROM t)
)
SELECT t.pnr, t.ticket_number, t.fare_class, t.settlement_date, t.currency,
       t.fare_amount                                    AS fare_issued,
       coalesce(d.decision, 'NOT_CANCELLED')            AS decision,
       d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END       AS approved_refund,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS refund_awaiting_review,
       t.fare_amount
         - CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END   AS projected_net,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN 'OPEN' ELSE 'FINAL' END                             AS settlement_status
FROM t
LEFT JOIN d ON d.ticket_number = t.ticket_number AND d.rn = 1
ORDER BY t.pnr, t.ticket_number
