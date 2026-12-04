-- Hop 8 reconciliation BY EVENT ID, for one run. One row per event_id that was received (archive) or decided
-- (decisions). Counts can balance while IDs don't, so every ID gets a status:
--   OK        received, exactly one terminal decision (decision_id = event_id; repeats of it are identical)
--   MISSING   received, no decision: it must be in the DLQ (bash day9/scripts/queues.sh, Day 7 trail.py) or in flight
--   EXTRA     a decision for an event this run never received: a bug, or a run id typo
--   OVERLAP   more than one DIFFERENT terminal decision for one event: never acceptable
-- Healthy: every row OK. A conflict record (decision_id <event>-conflict-<hash>) is listed in the conflicts column,
-- not counted as a terminal decision. Replays are archived again, so the archive is read as DISTINCT event_id.
WITH a AS (
  SELECT DISTINCT json_extract_scalar(body, '$.event_id') AS event_id
  FROM archive
  WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d')
), d AS (
  SELECT event_id,
         count(DISTINCT decision || '|' || refund_rule_id || '|' || refund_amount) FILTER (WHERE decision_id = event_id) AS terminal,
         count(DISTINCT decision_id) FILTER (WHERE decision_id <> event_id)                                           AS conflicts,
         max(decision || ' ' || refund_rule_id) FILTER (WHERE decision_id = event_id)                                 AS outcome
  FROM decisions
  WHERE correlation_id LIKE '{run}-%' AND ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d')
  GROUP BY event_id
)
SELECT coalesce(a.event_id, d.event_id)  AS event_id,
       a.event_id IS NOT NULL            AS received,
       coalesce(d.terminal, 0)           AS terminal_decisions,
       coalesce(d.conflicts, 0)          AS conflicts,
       coalesce(d.outcome, '-')          AS outcome,
       CASE WHEN a.event_id IS NULL THEN 'EXTRA'
            WHEN coalesce(d.terminal, 0) = 0 THEN 'MISSING'
            WHEN d.terminal > 1 THEN 'OVERLAP'
            ELSE 'OK' END                AS status
FROM a
FULL OUTER JOIN d ON d.event_id = a.event_id
ORDER BY status DESC, event_id
