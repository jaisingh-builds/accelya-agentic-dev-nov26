-- R3: one row per expected event id. Healthy: every status OK, conflicts 0. (OVERLAP = a money defect, MISSING = see explain)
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
ex AS (
  SELECT event_id, max(pnr) AS pnr, max(ticket_number) AS ticket_number FROM (
    SELECT 'evt-{run}-' || pnr AS event_id, pnr, ticket_number FROM tk
    UNION ALL SELECT event_id, pnr, ticket_number FROM orig
    UNION ALL SELECT event_id, pnr, ticket_number FROM dec WHERE event_id IS NOT NULL
  ) GROUP BY event_id
),
o AS (SELECT event_id, count(DISTINCT message_id) AS original_rows, count(*) AS archive_lines FROM orig GROUP BY event_id),
r AS (SELECT event_id, count(DISTINCT message_id) AS replay_rows FROM repl GROUP BY event_id),
t AS (
  SELECT event_id, count(*) AS terminal_rows,
         count(DISTINCT concat(coalesce(decision, ''), '|', coalesce(refund_rule_id, ''), '|', coalesce(refund_amount, ''))) AS distinct_terminal,
         max(decision) AS decision, max(refund_rule_id) AS refund_rule_id, max(refund_amount) AS refund_amount
  FROM term GROUP BY event_id
),
c AS (SELECT event_id, count(DISTINCT decision_id) AS conflicts FROM dec WHERE decision_id <> event_id AND starts_with(decision_id, event_id || '-conflict-') GROUP BY event_id),
j AS (
  SELECT ex.event_id, ex.pnr, ex.ticket_number,
         coalesce(o.original_rows, 0) AS original_rows, coalesce(r.replay_rows, 0) AS replay_rows,
         coalesce(o.archive_lines, 0) AS archive_lines, coalesce(t.terminal_rows, 0) AS terminal_rows,
         coalesce(t.distinct_terminal, 0) AS distinct_terminal, t.decision, t.refund_rule_id, t.refund_amount,
         coalesce(c.conflicts, 0) AS conflicts, (k.ticket_number IS NOT NULL) AS has_ticket
  FROM ex LEFT JOIN o ON o.event_id = ex.event_id LEFT JOIN r ON r.event_id = ex.event_id
          LEFT JOIN t ON t.event_id = ex.event_id LEFT JOIN c ON c.event_id = ex.event_id
          LEFT JOIN tk k ON k.ticket_number = ex.ticket_number
)
SELECT j.event_id, j.pnr, j.ticket_number, j.original_rows, j.replay_rows, j.archive_lines, j.distinct_terminal,
       j.decision, j.refund_rule_id, j.refund_amount, j.conflicts,
       CASE WHEN j.distinct_terminal > 1 THEN 'OVERLAP'
            WHEN NOT j.has_ticket THEN 'NO_ISSUE'
            WHEN NOT regexp_like(j.event_id, '^evt-{run}-[A-Z0-9]{6}$') OR (j.terminal_rows > 0 AND j.original_rows = 0) THEN 'EXTRA'
            WHEN j.terminal_rows = 0 THEN 'MISSING'
            ELSE 'OK' END AS status,
       CASE WHEN j.distinct_terminal > 1 THEN 'two different decisions for one event: a money defect'
            WHEN NOT j.has_ticket THEN 'event of this run with no curated ticket (m5 did not curate it)'
            WHEN NOT regexp_like(j.event_id, '^evt-{run}-[A-Z0-9]{6}$') THEN 'decision on a run ticket under an event id that is not this run''s'
            WHEN j.terminal_rows > 0 AND j.original_rows = 0 THEN 'decision with no original archive row'
            WHEN j.terminal_rows = 0 AND j.original_rows = 0 THEN 'not received: check the HTTP code in the flow output'
            WHEN j.terminal_rows = 0 AND j.archive_lines >= 5 THEN 'hint: DLQ, confirm with queues.sh (plan O1)'
            WHEN j.terminal_rows = 0 THEN 'in flight or buffered: wait 2 min, queues.sh'
            WHEN j.conflicts > 0 THEN 'OK, but R-CONFLICT is open: see 15_open_reviews.sql'
            ELSE '' END AS explain,
       g.null_archive_lines, g.null_decision_lines
FROM j CROSS JOIN guard g
ORDER BY CASE WHEN regexp_like(j.event_id, '^evt-{run}-') THEN 0 ELSE 1 END, j.pnr, j.event_id
