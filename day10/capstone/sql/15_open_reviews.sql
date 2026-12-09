-- R4 / HITL: the open reviews of the run - every MANUAL_REVIEW a person still has to decide, oldest first.
-- "Open" because nothing in the estate records a reviewer's outcome yet (backlog): every MANUAL_REVIEW is open.
-- why: R-HIGHVALUE (refund >= threshold), R-RISK / R-RISKHIGH (model hold), R-NOMODEL (model unavailable),
--      R-FAREMISMATCH, R-UNKNOWN, R-DUPPENDING, R-CONFLICT (same event_id, different payload).
SELECT DISTINCT
       d.cancellation_timestamp,
       d.pnr,
       d.ticket_number,
       d.event_id,
       d.refund_rule_id,
       CAST(d.refund_amount AS DECIMAL(12,2)) AS held_refund,
       d.currency,
       d.correlation_id,
       date_diff('hour', from_iso8601_timestamp(d.cancellation_timestamp), current_timestamp) AS age_hours
FROM decisions d
WHERE d.ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
  AND d.correlation_id LIKE '{run}-%'
  AND d.decision = 'MANUAL_REVIEW'
ORDER BY d.cancellation_timestamp, d.event_id
