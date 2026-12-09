-- R4: projected settlement PER TICKET for the run: fare issued (Module 5 curated) minus the APPROVED refund (Module 8).
-- A MANUAL_REVIEW refund stays OPEN: it is not deducted until a reviewer decides (R-REVIEWED). Money: DECIMAL(12,2).
--   approved_refund  sum of APPROVE refunds for the ticket (the state machine allows one)
--   open_refund      the refund of the ticket's LATEST decision if that decision is MANUAL_REVIEW, else 0
--   status           SETTLED_NET (refund approved) | AWAITING_REVIEW | NO_REFUND (rejected) | NOT_CANCELLED
-- Only primary decisions (decision_id = event_id): an R-CONFLICT record never moves money.
WITH tickets AS (
  SELECT pnr, ticket_number, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI' AND source_key LIKE '%{run}%'
),
primary_decisions AS (
  SELECT ticket_number, event_id, decision, refund_rule_id, cancellation_timestamp,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY decision_id ORDER BY ingest_dt) AS copy_no
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND decision_id = event_id
),
per_ticket AS (
  SELECT ticket_number,
         sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS approved_refund,
         max_by(decision, cancellation_timestamp || event_id) AS last_decision,
         max_by(refund_rule_id, cancellation_timestamp || event_id) AS last_rule,
         max_by(refund_amount, cancellation_timestamp || event_id) AS last_refund
  FROM primary_decisions
  WHERE copy_no = 1
  GROUP BY ticket_number
)
SELECT t.pnr, t.ticket_number, t.currency, t.fare_amount,
       coalesce(p.last_decision, '-') AS decision,
       coalesce(p.last_rule, '-') AS refund_rule_id,
       coalesce(p.approved_refund, CAST(0 AS DECIMAL(12,2))) AS approved_refund,
       CASE WHEN p.last_decision = 'MANUAL_REVIEW' THEN p.last_refund ELSE CAST(0 AS DECIMAL(12,2)) END AS open_refund,
       CAST(t.fare_amount - coalesce(p.approved_refund, CAST(0 AS DECIMAL(12,2))) AS DECIMAL(12,2)) AS projected_net,
       CASE WHEN p.ticket_number IS NULL THEN 'NOT_CANCELLED'
            WHEN p.last_decision = 'MANUAL_REVIEW' THEN 'AWAITING_REVIEW'
            WHEN p.approved_refund > CAST(0 AS DECIMAL(12,2)) THEN 'SETTLED_NET'
            ELSE 'NO_REFUND' END AS status
FROM tickets t
LEFT JOIN per_ticket p ON p.ticket_number = t.ticket_number
ORDER BY t.pnr, t.ticket_number
