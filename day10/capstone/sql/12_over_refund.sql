-- R3: no refund above the fare. Every decision of the run against the ticket it refunds (the curated ticket issue is
-- the money owed). Expect 0 rows. Money is DECIMAL(12,2) on both sides: never double, never round().
--   ABOVE_FARE         refund_amount > fare_amount
--   CURRENCY_MISMATCH  the decision's currency is not the ticket's
--   NO_TICKET          a non-zero refund for a ticket the batch never issued in this run
WITH tickets AS (
  SELECT ticket_number, fare_amount, currency
  FROM curated_tickets
  WHERE airline_code = 'AI' AND source_key LIKE '%{run}%'
),
refunds AS (
  SELECT event_id, decision_id, ticket_number, decision, refund_rule_id, currency,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
)
SELECT r.event_id, r.decision_id, r.ticket_number, r.decision, r.refund_rule_id,
       r.refund_amount, t.fare_amount, r.currency AS refund_currency, t.currency AS fare_currency,
       CASE WHEN t.ticket_number IS NULL THEN 'NO_TICKET'
            WHEN r.currency <> t.currency THEN 'CURRENCY_MISMATCH'
            ELSE 'ABOVE_FARE' END AS problem
FROM refunds r
LEFT JOIN tickets t ON t.ticket_number = r.ticket_number
WHERE (t.ticket_number IS NULL AND r.refund_amount > CAST(0 AS DECIMAL(12,2)))
   OR r.currency <> t.currency
   OR r.refund_amount > t.fare_amount
ORDER BY r.event_id
