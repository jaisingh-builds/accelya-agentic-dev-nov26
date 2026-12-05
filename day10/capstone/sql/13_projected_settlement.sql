-- R4: projected settlement per ticket = fare issued - APPROVED refund. Before any remittance is matched: a projection.
--   APPROVE          the refund moves money: it is subtracted
--   MANUAL_REVIEW    the refund stays OPEN (awaiting_review): nothing is subtracted until a person decides
--   REJECT / none    nothing is subtracted
-- Money stays DECIMAL(12,2) end to end (the decision record carries it as a string: cast, never float).
-- run:  python3 day10/scripts/athena10.py day10/capstone/sql/13_projected_settlement.sql --run $L-d10-001
WITH t AS (
  SELECT ticket_number, max(pnr) AS pnr, max(currency) AS currency, max(fare_amount) AS fare_amount
  FROM curated_tickets
  WHERE source_key LIKE '%{run}%'
  GROUP BY ticket_number
),
d AS (
  SELECT ticket_number, decision, refund_rule_id, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY event_id ORDER BY decision_id) AS rn
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
)
SELECT t.pnr, t.ticket_number, t.currency, t.fare_amount,
       d.decision, d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS approved_refund,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS awaiting_review,
       t.fare_amount - CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END AS projected_net
FROM t
LEFT JOIN d ON t.ticket_number = d.ticket_number AND d.rn = 1
ORDER BY t.pnr
