-- R4: the refunds a person still has to decide (MANUAL_REVIEW), oldest cancellation first.
-- These are excluded from projected_net until a reviewer approves or rejects them.
SELECT event_id,
       pnr,
       ticket_number,
       refund_rule_id,
       CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
       currency,
       cancellation_timestamp,
       correlation_id
FROM decisions
WHERE correlation_id LIKE '{run}-%'
  AND decision = 'MANUAL_REVIEW'
ORDER BY cancellation_timestamp, event_id
