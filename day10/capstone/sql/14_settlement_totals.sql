-- R4: the totals of query 13, per currency. gross - approved_refunds = net; awaiting_review is NOT in net (still open).
-- run:  python3 day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql --run $L-d10-001
WITH t AS (
  SELECT ticket_number, max(currency) AS currency, max(fare_amount) AS fare_amount
  FROM curated_tickets
  WHERE source_key LIKE '%{run}%'
  GROUP BY ticket_number
),
d AS (
  SELECT ticket_number, decision, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY event_id ORDER BY decision_id) AS rn
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
)
SELECT t.currency,
       count(*) AS tickets,
       sum(t.fare_amount) AS gross,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS approved_refunds,
       sum(t.fare_amount) - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS projected_net,
       sum(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS awaiting_review,
       count_if(d.decision = 'MANUAL_REVIEW') AS open_reviews
FROM t
LEFT JOIN d ON t.ticket_number = d.ticket_number AND d.rn = 1
GROUP BY t.currency
