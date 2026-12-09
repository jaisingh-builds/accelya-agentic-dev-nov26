-- R3: no refund above the fare. Expect 0 rows.
-- The fare is the one Module 5 curated from the ticket-issue file (the issued truth), joined by ticket_number.
-- Two checks (REFERENCE_ARCHITECTURE hop 8: "approved refund_amount per ticket_number must never exceed the fare"):
--   REFUND_ABOVE_FARE   one decision's refund_amount > fare (any decision: a reviewer must not see an impossible amount)
--   APPROVED_SUM_ABOVE  the SUM of APPROVED refunds per ticket > fare (two approvals each under the fare, together over)
--   NO_ISSUED_TICKET / CURRENCY_MISMATCH: fare unknown or not comparable = can't prove the refund is safe
-- DISTINCT per event_id first: Firehose is at-least-once (hop 6), a duplicate line must not double an approval.
-- Window: last 14 days of decisions; curated tickets settling from 14 days ago on (a ticket settles within 12 days of
-- issue). Both bounds let partition projection prune instead of reading the whole history.
WITH decided AS (
  SELECT DISTINCT event_id, pnr, ticket_number, currency, decision, refund_rule_id,
         CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
),
issued AS (
  SELECT ticket_number, currency, fare_amount
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND settlement_date >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
    AND source_key LIKE '%_{run}.csv'
),
per_decision AS (
  SELECT d.event_id, d.pnr, d.ticket_number, d.decision, d.refund_rule_id, d.refund_amount, t.fare_amount,
         CASE WHEN t.ticket_number IS NULL     THEN 'NO_ISSUED_TICKET'
              WHEN d.currency <> t.currency    THEN 'CURRENCY_MISMATCH'
              ELSE 'REFUND_ABOVE_FARE' END AS problem
  FROM decided d
  LEFT JOIN issued t ON t.ticket_number = d.ticket_number
  WHERE t.ticket_number IS NULL OR d.currency <> t.currency OR d.refund_amount > t.fare_amount
),
per_ticket AS (
  SELECT '(sum of ' || CAST(count(*) AS varchar) || ' approvals)' AS event_id,
         max(d.pnr) AS pnr, d.ticket_number, 'APPROVE' AS decision, '-' AS refund_rule_id,
         sum(d.refund_amount) AS refund_amount, t.fare_amount, 'APPROVED_SUM_ABOVE_FARE' AS problem
  FROM decided d
  JOIN issued t ON t.ticket_number = d.ticket_number AND t.currency = d.currency
  WHERE d.decision = 'APPROVE'
  GROUP BY d.ticket_number, t.fare_amount
  HAVING sum(d.refund_amount) > t.fare_amount
)
SELECT * FROM per_decision
UNION ALL
SELECT * FROM per_ticket
ORDER BY ticket_number, event_id
