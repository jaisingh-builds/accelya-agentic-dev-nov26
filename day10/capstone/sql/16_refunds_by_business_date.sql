-- R4, exactly as REFERENCE_ARCHITECTURE hop 8 defines settlement: SUM(refund_amount) (DECIMAL(12,2)) per business_date
-- and currency where decision = 'APPROVE'. business_date = the date of cancellation_timestamp in the settlement timezone
-- (hop 6: parameter SettlementTz, default UTC until Accelya confirms), NOT ingest_dt (arrival time).
-- 14_settlement_totals.sql is the capstone view (fare issued - approved refund, per BSP settlement_date); this one is the
-- refund side alone, the way the reference reports it. DISTINCT per event_id: Firehose is at-least-once.
WITH decided AS (
  SELECT DISTINCT event_id, currency, decision, cancellation_timestamp,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
)
SELECT CAST(from_iso8601_timestamp(cancellation_timestamp) AT TIME ZONE 'UTC' AS date) AS business_date,
       currency,
       count(*)           AS approved,
       sum(refund_amount) AS approved_refunds
FROM decided
WHERE decision = 'APPROVE'
GROUP BY 1, 2
ORDER BY 1, 2
