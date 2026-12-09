-- R3: no refund above the fare issued. Healthy = 0 rows. Money is DECIMAL(12,2) on both sides, never double.
-- Every decision of the run is checked, not only the APPROVEs: a REJECT or MANUAL_REVIEW must not carry a bigger amount either.
SELECT d.event_id, d.ticket_number, d.refund_rule_id, d.decision,
       t.fare_amount AS fare_issued,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount
FROM decisions d
JOIN curated_tickets t ON t.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}-%'
  AND d.ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
  AND CAST(d.refund_amount AS DECIMAL(12,2)) > t.fare_amount
ORDER BY d.event_id
