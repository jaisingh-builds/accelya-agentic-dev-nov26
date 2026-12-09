-- R4 / H2: the refunds a human still has to decide, oldest first. They are NOT in projected_net.
-- "Open" = the ticket's LATEST decision is MANUAL_REVIEW (REFERENCE_ARCHITECTURE §5a H2: listed until closed). A later
-- refund_correction (R-REVIEWED) or any later decision closes it, so a closed review drops off this list.
-- Latest = max by (cancellation_timestamp, event_id), the R-STALE order. DISTINCT: Firehose is at-least-once.
-- age_hours / over_sla: H2's 24 h review SLA, from the cancellation's business time (the decision follows within seconds).
-- Window: 14 days (see 11_reconcile.sql).
WITH decided AS (
  SELECT DISTINCT event_id, correlation_id, pnr, ticket_number, decision, refund_rule_id, currency,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount, cancellation_timestamp,
         pins.model_version AS model_version
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
),
latest AS (
  SELECT *, row_number() OVER (PARTITION BY ticket_number
                               ORDER BY cancellation_timestamp DESC, event_id DESC) AS rn
  FROM decided
)
SELECT event_id, correlation_id, pnr, ticket_number, refund_rule_id, currency, refund_amount,
       cancellation_timestamp, model_version,
       date_diff('hour', from_iso8601_timestamp(cancellation_timestamp), current_timestamp) AS age_hours,
       date_diff('hour', from_iso8601_timestamp(cancellation_timestamp), current_timestamp) > 24 AS over_sla
FROM latest
WHERE rn = 1
  AND decision = 'MANUAL_REVIEW'
ORDER BY cancellation_timestamp, event_id
