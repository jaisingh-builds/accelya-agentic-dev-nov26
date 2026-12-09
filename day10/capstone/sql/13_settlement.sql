-- R4: projected settlement per ticket = fare issued - APPROVED refund.
-- MANUAL_REVIEW refunds stay open (shown, not deducted); REJECT and "no cancellation" deduct nothing.
-- Tickets of THIS run only: the curated row's source_key ends with the run's file name.
-- The latest decision per ticket orders by (cancellation_timestamp, event_id): the same order decide() uses for
-- R-STALE, so a timestamp tie can't pick an arbitrary row. Window: 14 days (see 11_reconcile.sql).
WITH issued AS (
  SELECT pnr, ticket_number, fare_class, origin || '-' || destination AS od_pair, currency, fare_amount,
         settlement_date
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND source_key LIKE '%_{run}.csv'
),
decided AS (
  SELECT ticket_number,
         max_by(decision, cancellation_timestamp || '|' || event_id)       AS decision,
         max_by(refund_rule_id, cancellation_timestamp || '|' || event_id) AS refund_rule_id,
         max_by(CAST(refund_amount AS DECIMAL(12,2)), cancellation_timestamp || '|' || event_id) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
  GROUP BY ticket_number
)
SELECT i.pnr, i.ticket_number, i.fare_class, i.od_pair, i.settlement_date, i.currency,
       i.fare_amount,
       coalesce(d.decision, 'NOT_CANCELLED')                                      AS decision,
       d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END       AS approved_refund,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS open_review,
       i.fare_amount
         - CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END   AS projected_net
FROM issued i
LEFT JOIN decided d ON d.ticket_number = i.ticket_number
ORDER BY i.pnr
