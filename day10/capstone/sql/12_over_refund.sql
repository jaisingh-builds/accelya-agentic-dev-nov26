-- R3 money guard: expect 0 rows.
-- Any ticket of the run whose APPROVED refunds (summed, deduped by decision_id) exceed the fare issued, any refund
-- in a different currency from the ticket, and any decision on a ticket Module 5 never curated (nothing to settle against).
WITH issued AS (
  SELECT ticket_number, fare_amount, currency
  FROM curated_tickets
  WHERE settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND airline_code = 'AI'
    AND source_key LIKE '%\_{run}.csv' ESCAPE '\'   -- exact file suffix: run -001 must not match -0010
),
decided AS (
  SELECT DISTINCT decision_id, ticket_number, decision, currency, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
    AND decision_id = event_id
),
per_ticket AS (
  SELECT ticket_number,
         sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE DECIMAL '0.00' END) AS approved_refund,
         max(refund_amount)                                                             AS largest_refund,
         array_join(array_agg(DISTINCT currency), ',')                                  AS currencies
  FROM decided
  GROUP BY ticket_number
)
SELECT p.ticket_number, i.fare_amount, i.currency, p.approved_refund, p.largest_refund, p.currencies,
       CASE WHEN i.ticket_number IS NULL            THEN 'no_issued_ticket'
            WHEN p.currencies <> i.currency         THEN 'currency_mismatch'
            WHEN p.approved_refund > i.fare_amount  THEN 'approved_above_fare'
            ELSE 'any_refund_above_fare' END AS problem
FROM per_ticket p
LEFT JOIN issued i ON i.ticket_number = p.ticket_number
WHERE i.ticket_number IS NULL
   OR p.currencies <> i.currency
   OR p.approved_refund > i.fare_amount
   OR p.largest_refund > i.fare_amount
