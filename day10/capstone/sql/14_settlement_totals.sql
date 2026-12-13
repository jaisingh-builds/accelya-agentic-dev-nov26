-- R4 in total, per currency (never summed across currencies): GROUPING SETS by settlement day and a TOTAL row.
-- Healthy: fare_breaks = 0 (curated fare = archived event fare for every ticket: two pipelines agree), not_decided = 0.
-- Scope by ID, never by time alone (plan 3.2 rule 1). Partitions are wide on purpose (rule 2). Money is DECIMAL (rule 4).
WITH tk AS (
  SELECT DISTINCT pnr, ticket_number, currency, fare_amount, settlement_date, airline_code
  FROM curated_tickets
  WHERE airline_code = 'AI'
    AND settlement_date BETWEEN date_format(current_date - interval '14' day, '%Y-%m-%d') AND date_format(current_date + interval '14' day, '%Y-%m-%d')
    AND regexp_like(source_key, '_{run}\.csv$')
),
arch AS (
  SELECT message_id, correlation_id, sent_timestamp,
         json_extract_scalar(body, '$.event_id') AS event_id,
         json_extract_scalar(body, '$.pnr') AS pnr,
         json_extract_scalar(body, '$.ticket_number') AS ticket_number,
         json_extract_scalar(body, '$.fare_amount') AS fare_text
  FROM archive
  WHERE ingest_dt >= date_format(current_date - interval '3' day, '%Y-%m-%d') AND message_id IS NOT NULL
),
orig AS (SELECT * FROM arch WHERE regexp_like(correlation_id, '^{run}-[A-Z0-9]{6}$')),
repl AS (SELECT * FROM arch WHERE regexp_like(correlation_id, '^{run}-rp[0-9]+-[A-Z0-9]{6}$')),
-- rule 3: dedupe on the whole content, so only identical (re-emitted) rows merge and a second, different decision stays visible
dec AS (
  SELECT DISTINCT decision_id, event_id, ticket_number, pnr, currency, decision, refund_rule_id, refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - interval '3' day, '%Y-%m-%d') AND decision_id IS NOT NULL
    AND (regexp_like(event_id, '^evt-{run}-[A-Z0-9]{6}$')
         OR ticket_number IN (SELECT ticket_number FROM tk)
         OR event_id IN (SELECT event_id FROM orig))
),
term AS (SELECT * FROM dec WHERE decision_id = event_id),
ef AS (SELECT event_id, max(CAST(fare_text AS DECIMAL(12,2))) AS event_fare FROM orig GROUP BY event_id),
-- rule 5: a damaged JSON line becomes an all-NULL row and would vanish from every filter above; count them first
guard AS (
  SELECT (SELECT count_if(message_id IS NULL) FROM archive WHERE ingest_dt >= date_format(current_date - interval '3' day, '%Y-%m-%d')) AS null_archive_lines,
         (SELECT count_if(decision_id IS NULL) FROM decisions WHERE ingest_dt >= date_format(current_date - interval '3' day, '%Y-%m-%d')) AS null_decision_lines
),
tkt AS (
  SELECT k.pnr, k.ticket_number, k.currency, k.fare_amount, k.settlement_date, k.airline_code, e.event_fare,
         coalesce(sum(CASE WHEN d.decision = 'APPROVE' THEN CAST(d.refund_amount AS DECIMAL(12,2)) END), CAST(0 AS DECIMAL(12,2))) AS approved,
         count(d.decision_id) AS decided_rows,
         count_if(d.decision = 'MANUAL_REVIEW' AND d.refund_rule_id IN ('R-HIGHVALUE', 'R-RISK', 'R-RISKHIGH', 'R-NOMODEL', 'R-FAREMISMATCH', 'R-UNKNOWN')) AS review_rows,
         coalesce(max(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN CAST(d.refund_amount AS DECIMAL(12,2)) END), CAST(0 AS DECIMAL(12,2))) AS review_amount,
         count_if(d.refund_rule_id IN ('R-FAREMISMATCH', 'R-UNKNOWN')) AS amount_unknown_rows,
         max(d.refund_rule_id) FILTER (WHERE d.decision = 'MANUAL_REVIEW') AS review_rule,
         (SELECT count(*) FROM dec x WHERE x.ticket_number = k.ticket_number AND x.refund_rule_id = 'R-REVIEWED') AS reviewed_rows
  FROM tk k LEFT JOIN term d ON d.event_id = 'evt-{run}-' || k.pnr
            LEFT JOIN ef e ON e.event_id = 'evt-{run}-' || k.pnr
  GROUP BY k.pnr, k.ticket_number, k.currency, k.fare_amount, k.settlement_date, k.airline_code, e.event_fare
),
t AS (
  SELECT *, (review_rows > 0 AND reviewed_rows = 0 AND approved = 0) AS open_review,
         fare_amount - approved AS projected_net
  FROM tkt
),
f AS (
  SELECT settlement_date, airline_code, currency, fare_amount, approved, projected_net, open_review, review_amount, event_fare,
         (approved = 0 AND NOT open_review AND decided_rows = 0) AS not_decided
  FROM t
)
SELECT CASE WHEN grouping(settlement_date) = 1 THEN 'TOTAL' ELSE 'SETTLEMENT_DAY' END AS level,
       settlement_date, airline_code, currency, count(*) AS tickets, sum(fare_amount) AS gross_issued,
       sum(approved) AS refunds_approved, sum(projected_net) AS projected_net,
       -- independent check: the batch path (m4 -> m5 curated) and the real-time path (API -> archive) carry the same fare
       count_if(event_fare IS NULL OR event_fare <> fare_amount) AS fare_breaks,
       count_if(open_review) AS open_reviews,
       coalesce(sum(CASE WHEN open_review THEN review_amount END), CAST(0 AS DECIMAL(12,2))) AS open_review_amount,
       count_if(not_decided) AS not_decided
FROM f
GROUP BY GROUPING SETS ((settlement_date, airline_code, currency), (currency))
ORDER BY 1 DESC, 2, 4
