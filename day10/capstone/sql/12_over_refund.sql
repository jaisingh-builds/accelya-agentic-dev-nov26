-- R3: no refund above the fare. Expect 0 rows.
-- The fare is the one Module 5 curated from the ticket-issue file (the issued truth), joined by ticket_number.
-- A decision with no curated ticket is listed too (fare unknown = can't prove the refund is safe).
-- Window: last 14 days of decisions; curated tickets settling from 14 days ago on (a ticket settles within 12 days
-- of issue). Both bounds let partition projection prune instead of reading the whole history.
SELECT d.event_id, d.pnr, d.ticket_number, d.decision, d.refund_rule_id,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount,
       t.fare_amount,
       CASE WHEN t.ticket_number IS NULL THEN 'NO_ISSUED_TICKET' ELSE 'REFUND_ABOVE_FARE' END AS problem
FROM decisions d
LEFT JOIN curated_tickets t
       ON t.ticket_number = d.ticket_number
      AND t.airline_code = 'AI'
      AND t.settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
      AND t.source_key LIKE '%_{run}.csv'
WHERE d.correlation_id LIKE '{run}-%'
  AND d.ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
  AND (t.ticket_number IS NULL
       OR CAST(d.refund_amount AS DECIMAL(12,2)) > t.fare_amount
       OR d.currency <> t.currency)
ORDER BY d.event_id
