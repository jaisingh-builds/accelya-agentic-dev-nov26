-- Over-refund check across the whole flow: approved refunds (decisions, Modules 7-8) against the fare the airline
-- issued (curated tickets, Modules 4-5). A healthy system returns ZERO rows.
--   refunded > fare_amount     paid back more than was paid
--   fare_amount is NULL        refunded a ticket the batch side never issued (a broken 4 -> 5 wiring, or a bad ticket)
WITH r AS (
  SELECT ticket_number, currency, sum(CAST(refund_amount AS DECIMAL(12,2))) AS refunded
  FROM (SELECT DISTINCT decision_id, ticket_number, currency, refund_amount
        FROM decisions
        WHERE decision = 'APPROVE' AND correlation_id LIKE '{run}-%' AND ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d'))
  GROUP BY ticket_number, currency
)
SELECT r.ticket_number, r.currency, t.fare_amount, r.refunded
FROM r
LEFT JOIN curated_tickets t ON t.ticket_number = r.ticket_number
WHERE t.ticket_number IS NULL OR r.refunded > t.fare_amount
