-- R4: projected settlement in total, per currency (never add INR to USD).
--   gross = fares issued · approved_refunds = APPROVE only · net = gross - approved_refunds
--   awaiting_review = MANUAL_REVIEW refunds still open (not deducted, not settled)
WITH t AS (
  SELECT ticket_number, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI' AND strpos(source_key, '_{run}.csv') > 0
),
d AS (
  SELECT ticket_number, decision, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
         row_number() OVER (PARTITION BY ticket_number ORDER BY cancellation_timestamp DESC, decision_id DESC) AS rn
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND ticket_number IN (SELECT ticket_number FROM t)
)
SELECT t.currency,
       count(*)                                                                         AS tickets,
       sum(t.fare_amount)                                                               AS gross,
       sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END)            AS approved_refunds,
       sum(t.fare_amount) - sum(CASE WHEN d.decision = 'APPROVE' THEN d.refund_amount ELSE 0 END) AS net,
       count_if(d.decision = 'MANUAL_REVIEW')                                           AS reviews_open,
       sum(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN d.refund_amount ELSE 0 END)      AS awaiting_review,
       count_if(d.decision = 'APPROVE')                                                 AS approved,
       count_if(d.decision = 'REJECT')                                                  AS rejected,
       count_if(d.decision IS NULL)                                                     AS not_cancelled
FROM t
LEFT JOIN d ON d.ticket_number = t.ticket_number AND d.rn = 1
GROUP BY t.currency
ORDER BY t.currency
