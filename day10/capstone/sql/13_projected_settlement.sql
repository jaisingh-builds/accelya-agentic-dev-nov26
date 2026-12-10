-- R4: projected settlement PER TICKET = fare issued (Module 5 curated) minus the APPROVED refund (the decider's decision).
-- MANUAL_REVIEW refunds stay OPEN: shown in refund_open, not deducted. No remittance is matched (that is the next increment).
-- One decision per event ID: the original (decision_id = event_id) wins over a conflict record.
WITH d AS (
  SELECT event_id, pnr, ticket_number, decision, refund_rule_id, cast(refund_amount AS decimal(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY event_id ORDER BY (decision_id = event_id) DESC, decision_id) AS rn
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
)
SELECT d.pnr, d.ticket_number, t.fare_amount AS fare_issued, d.decision, d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE cast(0 AS decimal(12,2)) END AS refund_approved,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE cast(0 AS decimal(12,2)) END AS refund_open,
       t.fare_amount - CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE cast(0 AS decimal(12,2)) END AS projected_net,
       CASE d.decision WHEN 'APPROVE' THEN 'NET_OF_REFUND'
                       WHEN 'MANUAL_REVIEW' THEN 'AWAITING_REVIEW'
                       ELSE 'NO_REFUND' END AS settlement_status
FROM d
LEFT JOIN curated_tickets t ON t.ticket_number = d.ticket_number AND t.airline_code = 'AI'
WHERE d.rn = 1
ORDER BY d.pnr
