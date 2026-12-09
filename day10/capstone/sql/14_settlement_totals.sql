-- R4: projected settlement IN TOTAL for the run, per currency: gross issued, approved refunds, projected net, and what
-- is still awaiting review (open, NOT deducted). Same rules as 13_settlement.sql. Money: DECIMAL(12,2), never double.
-- Check: gross_issued - approved_refunds = projected_net.
WITH tickets AS (
  SELECT ticket_number, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI' AND source_key LIKE '%{run}%'
),
primary_decisions AS (
  SELECT ticket_number, event_id, decision, cancellation_timestamp,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY decision_id ORDER BY ingest_dt) AS copy_no
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND decision_id = event_id
),
per_ticket AS (
  SELECT ticket_number,
         sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS approved_refund,
         max_by(decision, cancellation_timestamp || event_id) AS last_decision,
         max_by(refund_amount, cancellation_timestamp || event_id) AS last_refund
  FROM primary_decisions
  WHERE copy_no = 1
  GROUP BY ticket_number
)
SELECT t.currency,
       count(*) AS tickets,
       sum(t.fare_amount) AS gross_issued,
       sum(coalesce(p.approved_refund, CAST(0 AS DECIMAL(12,2)))) AS approved_refunds,
       sum(t.fare_amount - coalesce(p.approved_refund, CAST(0 AS DECIMAL(12,2)))) AS projected_net,
       count_if(p.last_decision = 'MANUAL_REVIEW') AS awaiting_review,
       sum(CASE WHEN p.last_decision = 'MANUAL_REVIEW' THEN p.last_refund ELSE CAST(0 AS DECIMAL(12,2)) END) AS open_refunds
FROM tickets t
LEFT JOIN per_ticket p ON p.ticket_number = t.ticket_number
GROUP BY t.currency
ORDER BY t.currency
