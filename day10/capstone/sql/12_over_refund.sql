-- R3: no refund above the fare. Expect 0 rows.
-- Fare issued = Module 5 curated (the ticket-issue file of this run); refund = the stored decision.
-- Also checked against the fare the cancellation event carried, in case the event and the issued fare disagree.
WITH t AS (
  SELECT ticket_number, fare_amount, currency
  FROM curated_tickets
  WHERE airline_code = 'AI' AND strpos(source_key, '_{run}.csv') > 0
),
d AS (
  SELECT event_id, pnr, ticket_number, decision, refund_rule_id, currency,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
),
e AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         max(CAST(json_extract_scalar(body, '$.fare_amount') AS DECIMAL(12,2))) AS event_fare
  FROM archive
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
  GROUP BY 1
)
SELECT d.event_id, d.pnr, d.ticket_number, d.decision, d.refund_rule_id, d.currency,
       t.fare_amount AS fare_issued, e.event_fare, d.refund_amount,
       CASE WHEN t.ticket_number IS NULL THEN 'NO_ISSUED_TICKET'
            WHEN d.currency <> t.currency THEN 'CURRENCY_MISMATCH'
            WHEN d.refund_amount > t.fare_amount THEN 'REFUND_ABOVE_FARE'
            ELSE 'REFUND_ABOVE_EVENT_FARE' END AS problem
FROM d
LEFT JOIN t ON t.ticket_number = d.ticket_number
LEFT JOIN e ON e.event_id = d.event_id
WHERE t.ticket_number IS NULL
   OR d.currency <> t.currency
   OR d.refund_amount > t.fare_amount
   OR d.refund_amount > e.event_fare
ORDER BY d.event_id
