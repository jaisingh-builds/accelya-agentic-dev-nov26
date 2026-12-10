-- R3: no refund above the fare. Expect ZERO rows.
-- A refund on a ticket that was never issued (no curated row) is also an over-refund.
SELECT d.event_id, d.ticket_number, d.decision, d.refund_rule_id,
       cast(d.refund_amount AS decimal(12,2)) AS refund_amount, t.fare_amount
FROM decisions d
LEFT JOIN curated_tickets t ON t.ticket_number = d.ticket_number AND t.airline_code = 'AI'
WHERE d.correlation_id LIKE '{run}-%'
  AND d.ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
  AND d.decision = 'APPROVE'
  AND (t.ticket_number IS NULL OR cast(d.refund_amount AS decimal(12,2)) > t.fare_amount)
ORDER BY d.event_id
