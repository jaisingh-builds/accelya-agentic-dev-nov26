-- R4: projected settlement in total, per BSP settlement_date and currency (never add INR to USD; never mix two
-- remittance dates). The refund side alone per business_date, as REFERENCE_ARCHITECTURE hop 8 reports it:
-- 16_refunds_by_business_date.sql.
-- gross = fares issued; refunds = APPROVED refunds; net = gross - refunds; awaiting review = MANUAL_REVIEW, still open.
-- Same latest-decision order and 14-day window as 13_settlement.sql.
WITH issued AS (
  SELECT ticket_number, settlement_date, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND source_key LIKE '%_{run}.csv'
),
decided AS (
  SELECT ticket_number,
         max_by(decision, cancellation_timestamp || '|' || event_id)                             AS decision,
         max_by(CAST(refund_amount AS DECIMAL(12,2)), cancellation_timestamp || '|' || event_id) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
  GROUP BY ticket_number
)
SELECT i.settlement_date,
       i.currency,
       count(*)                                                                      AS tickets,
       sum(i.fare_amount)                                                            AS gross_issued,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END)         AS approved_refunds,
       sum(i.fare_amount)
         - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END)     AS projected_net,
       count_if(d.decision = 'MANUAL_REVIEW')                                        AS reviews_open,
       sum(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE 0 END)   AS awaiting_review,
       count_if(d.decision IS NULL)                                                  AS not_cancelled
FROM issued i
LEFT JOIN decided d ON d.ticket_number = i.ticket_number
GROUP BY i.settlement_date, i.currency
ORDER BY i.settlement_date, i.currency
