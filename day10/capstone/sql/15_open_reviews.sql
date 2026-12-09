-- R4 / HITL: the run's refunds waiting for a person. No reviewer outcome is stored in `decisions`, so every
-- MANUAL_REVIEW decision of the run is still open. The amount is what the person is being asked to release.
SELECT d.event_id, d.pnr, d.ticket_number, d.refund_rule_id,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_held
FROM decisions d
WHERE d.correlation_id LIKE '{run}-%'
  AND d.decision = 'MANUAL_REVIEW'
  AND d.ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
ORDER BY refund_held DESC, d.event_id
