-- R4: projected settlement in total, per settlement date and currency.
-- gross = fares issued · approved = APPROVE refunds · net = gross - approved
-- awaiting review = MANUAL_REVIEW refunds still open (not deducted) · undecided = issued, no decision yet
WITH issued AS (
  SELECT ticket_number, currency, fare_amount, settlement_date
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND source_key LIKE '%{run}.csv'
),
decided AS (
  SELECT ticket_number,
         arbitrary(decision)                             AS decision,
         arbitrary(CAST(refund_amount AS DECIMAL(12,2))) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY 1
)
SELECT i.settlement_date,
       i.currency,
       count(*)                                                                                  AS tickets,
       sum(i.fare_amount)                                                                        AS gross_issued,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS approved_refunds,
       sum(i.fare_amount)
         - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS projected_net,
       count_if(d.decision = 'MANUAL_REVIEW')                                                    AS reviews_open,
       sum(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE CAST(0 AS DECIMAL(12,2)) END) AS awaiting_review,
       count_if(d.decision = 'REJECT')                                                           AS rejected,
       count_if(d.decision IS NULL)                                                              AS undecided
FROM issued i
LEFT JOIN decided d ON d.ticket_number = i.ticket_number
GROUP BY 1, 2
ORDER BY 1, 2
