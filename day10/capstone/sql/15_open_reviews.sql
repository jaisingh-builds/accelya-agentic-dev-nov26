-- R4: the open reviews of this run: refunds a human still has to decide (they keep the settlement OPEN).
-- R-HIGHVALUE = above the policy threshold · R-RISK / R-RISKHIGH = the model's band · R-NOMODEL = the model was
-- unavailable (timeout / cold), so the refund was parked for a human instead of being refused.
SELECT d.pnr, d.ticket_number, d.event_id, d.refund_rule_id, d.currency,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount,
       d.cancellation_timestamp,
       date_diff('minute', from_iso8601_timestamp(d.cancellation_timestamp), current_timestamp) AS open_minutes
FROM decisions d
WHERE d.ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
  AND d.correlation_id LIKE '{run}-%'
  AND d.decision = 'MANUAL_REVIEW'
ORDER BY d.refund_rule_id, d.pnr
