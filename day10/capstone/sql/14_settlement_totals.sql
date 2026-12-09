-- R4: the run's settlement totals per currency: gross issued, approved refunds, projected net, refunds awaiting review.
-- tickets_without_curated_row must be 0: a ticket missing from the curated data would silently shrink the gross.
WITH per_ticket AS (
  SELECT d.ticket_number, coalesce(t.currency, d.currency) AS currency, t.fare_amount AS fare_issued,
         CASE WHEN d.decision = 'APPROVE' THEN CAST(d.refund_amount AS DECIMAL(12,2)) ELSE CAST(0 AS DECIMAL(12,2)) END AS refund_approved,
         CASE WHEN d.decision = 'MANUAL_REVIEW' THEN CAST(d.refund_amount AS DECIMAL(12,2)) ELSE CAST(0 AS DECIMAL(12,2)) END AS awaiting_review
  FROM decisions d
  LEFT JOIN curated_tickets t
    ON t.ticket_number = d.ticket_number
   AND t.settlement_date >= CAST(date_add('day', -7, current_date) AS VARCHAR)
  WHERE d.correlation_id LIKE '{run}-%'
    AND d.ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
)
SELECT currency,
       count(*) AS tickets,
       count_if(fare_issued IS NULL) AS tickets_without_curated_row,
       sum(fare_issued) AS gross_issued,
       sum(refund_approved) AS refunds_approved,
       sum(fare_issued) - sum(refund_approved) AS projected_net,
       sum(awaiting_review) AS awaiting_review
FROM per_ticket
GROUP BY currency
ORDER BY currency
