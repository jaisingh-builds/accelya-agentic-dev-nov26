-- R3: no refund above the fare. Expect 0 rows.
-- The fare comes from the curated ticket (what was issued), not from the cancellation event. A decision with no curated
-- ticket also shows up here (fare is empty): a refund we cannot compare with a fare is not safe either.
-- run:  python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run $L-d10-001
WITH fare AS (
  SELECT ticket_number, max(fare_amount) AS fare_amount
  FROM curated_tickets
  WHERE source_key LIKE '%{run}%'
  GROUP BY ticket_number
)
SELECT d.event_id, d.ticket_number, d.decision, CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount, f.fare_amount
FROM decisions d
LEFT JOIN fare f ON d.ticket_number = f.ticket_number
WHERE d.correlation_id LIKE '{run}-%'
  AND (f.fare_amount IS NULL OR CAST(d.refund_amount AS DECIMAL(12,2)) > f.fare_amount)
ORDER BY d.event_id
