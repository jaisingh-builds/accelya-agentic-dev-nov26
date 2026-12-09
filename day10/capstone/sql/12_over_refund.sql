WITH issued AS (
    SELECT DISTINCT ticket_number, currency, fare_amount
    FROM curated_tickets WHERE strpos(source_key, '{run}.csv') > 0
)
SELECT d.event_id, d.ticket_number, d.currency, d.refund_amount, t.fare_amount
FROM decisions d LEFT JOIN issued t ON d.ticket_number = t.ticket_number AND d.currency = t.currency
WHERE starts_with(d.correlation_id, '{run}-')
  AND (t.ticket_number IS NULL OR try_cast(d.refund_amount AS decimal(12,2)) IS NULL
       OR cast(d.refund_amount AS decimal(12,2)) < DECIMAL '0.00'
       OR cast(d.refund_amount AS decimal(12,2)) > t.fare_amount)
