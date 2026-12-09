-- R4: the refunds that stay OPEN - tickets whose latest decision in the run is MANUAL_REVIEW (H1 in the reference
-- architecture). A reviewer closes one with a refund_correction (R-REVIEWED); until then it is not in projected_net.
-- correlation_id is the handle for the trace: python3 day9/scripts/insights.py trace 30 --run <correlation_id>
WITH primary_decisions AS (
  SELECT ticket_number, event_id, pnr, correlation_id, decision, refund_rule_id, cancellation_timestamp,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY decision_id ORDER BY ingest_dt) AS copy_no
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND decision_id = event_id
),
latest AS (
  SELECT *, row_number() OVER (PARTITION BY ticket_number ORDER BY cancellation_timestamp DESC, event_id DESC) AS rn
  FROM primary_decisions
  WHERE copy_no = 1
)
SELECT event_id, pnr, ticket_number, refund_rule_id, refund_amount AS open_refund, correlation_id, cancellation_timestamp
FROM latest
WHERE rn = 1 AND decision = 'MANUAL_REVIEW'
ORDER BY cancellation_timestamp, event_id
