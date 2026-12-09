-- R4: projected settlement per ticket = fare issued - APPROVED refund.
-- PROJECTED, not settled: no remittance is matched (scope gap, in the backlog).
-- MANUAL_REVIEW: the refund stays OPEN (awaiting_review) and is NOT deducted until a person approves it.
-- REJECT or no cancellation: nothing is refunded, net = fare.
-- The stored decision only (decision_id = event_id): an R-CONFLICT record never changes money.
-- Run: python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement.sql --run $L-d10-001
WITH issued AS (
  SELECT pnr, ticket_number, currency, fare_amount, settlement_date
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
),
decided AS (
  SELECT DISTINCT ticket_number, decision, refund_rule_id, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= '2026-12-01'
    AND regexp_like(event_id, '^{run}-[A-Z0-9]{6}$')
    AND decision_id = event_id
),
per_ticket AS (
  SELECT i.pnr, i.ticket_number, i.currency, i.settlement_date, i.fare_amount,
         coalesce(d.decision, 'NOT_CANCELLED') AS decision,
         d.refund_rule_id,
         CASE WHEN d.decision = 'APPROVE'       THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS approved_refund,
         CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS awaiting_review
  FROM issued i
  LEFT JOIN decided d ON i.ticket_number = d.ticket_number
)
SELECT pnr, ticket_number, currency, settlement_date, fare_amount, decision, refund_rule_id,
       approved_refund, awaiting_review,
       fare_amount - approved_refund AS projected_net
FROM per_ticket
ORDER BY pnr
