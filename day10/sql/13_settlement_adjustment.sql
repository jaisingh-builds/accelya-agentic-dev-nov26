-- Refund -> PROJECTED settlement adjustment, one row per ticket of the run: what the airline issued (curated, Module 5),
-- what the decider decided (Modules 7-8), and what is projected to settle (before any remittance
-- is matched: Day 5 settlement_recon is not run for these tickets). Only an APPROVE moves money; a
-- MANUAL_REVIEW adjusts nothing until a person decides it (H1).
SELECT t.settlement_date, t.ticket_number, t.pnr, t.currency, t.fare_amount,
       d.decision, d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN d.refund ELSE CAST(0 AS DECIMAL(12,2)) END                 AS refund,
       t.fare_amount - CASE WHEN d.decision = 'APPROVE' THEN d.refund ELSE CAST(0 AS DECIMAL(12,2)) END AS projected_net_settlement
FROM (SELECT DISTINCT decision_id, ticket_number, decision, refund_rule_id, CAST(refund_amount AS DECIMAL(12,2)) AS refund
      FROM decisions
      WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d')) d
JOIN curated_tickets t ON t.ticket_number = d.ticket_number
ORDER BY t.settlement_date, t.ticket_number
