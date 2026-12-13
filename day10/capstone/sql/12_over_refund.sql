-- No refund above the fare. Healthy: 0 rows (the checklist's test). Any row is a defect: OVER_FARE, REFUNDED_TWICE, CURRENCY_MISMATCH, NO_ISSUE_RECORD.
-- 11 proves the scope is not empty (6 OK rows), so 0 rows here cannot hide a broken scope.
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
appr AS (
  SELECT ticket_number, count(*) AS approve_rows, count(DISTINCT event_id) AS approve_events,
         sum(CAST(refund_amount AS DECIMAL(12,2))) AS approved, max(currency) AS refund_ccy, count(DISTINCT currency) AS ccy_n
  FROM term WHERE decision = 'APPROVE' GROUP BY ticket_number
)
SELECT * FROM (
SELECT coalesce(k.ticket_number, a.ticket_number) AS ticket_number, k.pnr, k.currency, k.fare_amount,
       coalesce(a.approved, CAST(0 AS DECIMAL(12,2))) AS approved_total, coalesce(a.approve_rows, 0) AS approve_rows,
       CASE WHEN k.ticket_number IS NULL THEN 'NO_ISSUE_RECORD'
            WHEN a.approved IS NULL THEN 'OK'
            WHEN a.ccy_n > 1 OR a.refund_ccy <> k.currency THEN 'CURRENCY_MISMATCH'
            WHEN a.approve_rows > 1 THEN 'REFUNDED_TWICE'
            WHEN a.approved > k.fare_amount THEN 'OVER_FARE'
            ELSE 'OK' END AS status,
       g.null_archive_lines, g.null_decision_lines
FROM tk k FULL OUTER JOIN appr a ON a.ticket_number = k.ticket_number CROSS JOIN guard g
) WHERE status <> 'OK'
ORDER BY status, ticket_number
