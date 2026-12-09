-- R3: no refund above the fare. Expect 0 rows.
-- Every decision of the run against the fare ISSUED for that ticket (Module 5 curated = the money owed).
-- A decision whose ticket was never issued in this run is listed too (NO_ISSUE): money we can't check is a finding.
-- Run: python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run $L-d10-001
WITH issued AS (
  SELECT ticket_number, fare_amount, currency
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
),
decided AS (
  SELECT DISTINCT decision_id, event_id, ticket_number, currency, decision, refund_rule_id,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= '2026-12-01'
    AND regexp_like(event_id, '^{run}-[A-Z0-9]{6}$')
)
SELECT d.event_id, d.ticket_number, d.decision, d.refund_rule_id, d.refund_amount, i.fare_amount,
       CASE WHEN i.ticket_number IS NULL THEN 'NO_ISSUE'
            WHEN d.currency <> i.currency THEN 'CURRENCY'
            ELSE 'OVER_REFUND' END AS problem
FROM decided d
LEFT JOIN issued i ON d.ticket_number = i.ticket_number
WHERE i.ticket_number IS NULL
   OR d.currency <> i.currency
   OR d.refund_amount > i.fare_amount
ORDER BY d.event_id
