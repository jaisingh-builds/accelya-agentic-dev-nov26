-- R4: the refunds a human still has to decide (MANUAL_REVIEW), oldest first. They are NOT in projected_net.
-- Window: 14 days (see 11_reconcile.sql).
SELECT event_id, correlation_id, pnr, ticket_number, refund_rule_id, currency,
       CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
       cancellation_timestamp,
       pins.model_version                    AS model_version
FROM decisions
WHERE correlation_id LIKE '{run}-%'
  AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
  AND decision = 'MANUAL_REVIEW'
ORDER BY cancellation_timestamp, event_id
