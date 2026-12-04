-- PROJECTED settlement totals for the run (no remittance matched), per settlement date and currency (DECIMAL(12,2), never float):
-- gross issued, refunds approved, net to settle, and how many tickets wait for a reviewer.
WITH d AS (
  SELECT DISTINCT decision_id, ticket_number, decision, CAST(refund_amount AS DECIMAL(12,2)) AS refund
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d')
)
SELECT t.settlement_date, t.currency,
       count(*)                                                              AS tickets,
       sum(t.fare_amount)                                                    AS gross_issued,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund ELSE 0 END)        AS refunds_approved,
       sum(t.fare_amount) - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund ELSE 0 END) AS projected_net,
       count_if(d.decision = 'MANUAL_REVIEW')                                AS awaiting_review
FROM d
JOIN curated_tickets t ON t.ticket_number = d.ticket_number
GROUP BY t.settlement_date, t.currency
ORDER BY t.settlement_date, t.currency
