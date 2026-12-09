-- R4: projected settlement totals for the run, per settlement date and CURRENCY (never add INR to USD).
-- gross = fares issued; refunds = APPROVED only; net = gross - refunds; awaiting_review = held, not yet deducted.
-- Worst case if every review is approved: net_if_all_reviews_approved.
WITH issued AS (
  SELECT ticket_number, fare_amount, currency, settlement_date
  FROM curated_tickets
  WHERE settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND airline_code = 'AI'
    AND source_key LIKE '%\_{run}.csv' ESCAPE '\'   -- exact file suffix: run -001 must not match -0010
),
decided AS (
  SELECT DISTINCT decision_id, ticket_number, decision, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
    AND decision_id = event_id
),
per_ticket AS (
  SELECT ticket_number,
         sum(CASE WHEN decision = 'APPROVE'       THEN refund_amount ELSE DECIMAL '0.00' END) AS approved,
         sum(CASE WHEN decision = 'MANUAL_REVIEW' THEN refund_amount ELSE DECIMAL '0.00' END) AS held,
         count(CASE WHEN decision = 'MANUAL_REVIEW' THEN 1 END)                               AS reviews,
         count(CASE WHEN decision = 'REJECT' THEN 1 END)                                      AS rejects
  FROM decided
  GROUP BY ticket_number
)
SELECT i.settlement_date, i.currency,
       count(*)                                                        AS tickets,
       sum(i.fare_amount)                                              AS gross_issued,
       sum(coalesce(p.approved, DECIMAL '0.00'))                       AS approved_refunds,
       sum(i.fare_amount) - sum(coalesce(p.approved, DECIMAL '0.00'))  AS net_projected,
       sum(coalesce(p.reviews, 0))                                     AS awaiting_review,
       sum(coalesce(p.held, DECIMAL '0.00'))                           AS awaiting_review_amount,
       sum(coalesce(p.rejects, 0))                                     AS rejected,
       sum(i.fare_amount) - sum(coalesce(p.approved, DECIMAL '0.00'))
                          - sum(coalesce(p.held, DECIMAL '0.00'))      AS net_if_all_reviews_approved
FROM issued i
LEFT JOIN per_ticket p ON p.ticket_number = i.ticket_number
GROUP BY i.settlement_date, i.currency
ORDER BY i.settlement_date, i.currency
