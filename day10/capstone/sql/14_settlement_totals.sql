-- R4: projected settlement in total, per currency: gross issued, approved refunds, net, and what awaits review.
-- Same rules as 13_settlement.sql (approved refunds deducted; MANUAL_REVIEW stays open, not deducted).
-- Run: python3 day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql --run $L-d10-001
WITH issued AS (
  SELECT ticket_number, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
),
decided AS (
  SELECT DISTINCT ticket_number, decision, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= '2026-12-01'
    AND regexp_like(event_id, '^{run}-[A-Z0-9]{6}$')
    AND decision_id = event_id
)
SELECT i.currency,
       count(*)                                                                         AS tickets,
       sum(i.fare_amount)                                                               AS gross_issued,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END)            AS approved_refunds,
       sum(i.fare_amount) - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END) AS projected_net,
       sum(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE 0 END)      AS awaiting_review,
       count_if(d.decision = 'MANUAL_REVIEW')                                           AS open_reviews,
       count_if(d.decision = 'REJECT')                                                  AS rejected,
       count_if(d.decision IS NULL)                                                     AS not_cancelled
FROM issued i
LEFT JOIN decided d ON i.ticket_number = d.ticket_number
GROUP BY i.currency
ORDER BY i.currency
