-- R4: projected settlement per ticket of the run = fare issued - approved refund.
-- PROJECTED, not settled: no remittance is matched yet (backlog). A MANUAL_REVIEW refund is NOT deducted: it stays
-- open (held_refund) until a person decides. REJECT and no cancellation deduct nothing. DECIMAL throughout.
WITH issued AS (
  SELECT pnr, ticket_number, fare_class, fare_amount, currency, settlement_date
  FROM curated_tickets
  WHERE settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND airline_code = 'AI'
    AND source_key LIKE '%\_{run}.csv' ESCAPE '\'   -- exact file suffix: run -001 must not match -0010
),
decided AS (
  SELECT DISTINCT decision_id, ticket_number, decision, refund_rule_id, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
    AND decision_id = event_id
),
per_ticket AS (
  SELECT ticket_number,
         array_join(array_agg(decision || ' ' || refund_rule_id ORDER BY decision_id), '; ')          AS decisions,
         sum(CASE WHEN decision = 'APPROVE'       THEN refund_amount ELSE DECIMAL '0.00' END)         AS approved_refund,
         sum(CASE WHEN decision = 'MANUAL_REVIEW' THEN refund_amount ELSE DECIMAL '0.00' END)         AS held_refund,
         count(CASE WHEN decision = 'MANUAL_REVIEW' THEN 1 END)                                       AS open_reviews
  FROM decided
  GROUP BY ticket_number
)
SELECT i.settlement_date, i.pnr, i.ticket_number, i.fare_class, i.currency,
       i.fare_amount                                              AS fare_issued,
       coalesce(p.decisions, 'no cancellation')                   AS decision,
       coalesce(p.approved_refund, DECIMAL '0.00')                AS approved_refund,
       coalesce(p.held_refund, DECIMAL '0.00')                    AS held_refund,
       i.fare_amount - coalesce(p.approved_refund, DECIMAL '0.00') AS projected_net,
       CASE WHEN coalesce(p.open_reviews, 0) > 0 THEN 'AWAITING_REVIEW' ELSE 'PROJECTED' END AS status
FROM issued i
LEFT JOIN per_ticket p ON p.ticket_number = i.ticket_number
ORDER BY i.settlement_date, i.ticket_number
