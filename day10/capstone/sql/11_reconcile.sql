-- R3: every event ID of the run accounted for, matched by ID (not by count).
--   expected = every event the queue received for this run (archive, correlation_id <run>-...), one row per event_id
--   decided  = stored decision records for those event IDs, from ANY correlation id (so a replay that decided
--              again shows up as OVERLAP, not as a silent extra)
-- status: OK (archived, decided exactly once) · MISSING (archived, no decision: check the DLQ with
--         bash day9/scripts/queues.sh, or it is still in flight) · EXTRA (a decision for this run with no archived
--         event) · OVERLAP (decided more than once). archived > 1 = the same event was delivered again (replay).
WITH ev AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         max(json_extract_scalar(body, '$.pnr'))  AS pnr,
         count(*)                                 AS archived
  FROM archive
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
  GROUP BY 1
),
dc AS (
  SELECT event_id,
         count(*)                    AS decided,
         count(DISTINCT decision_id) AS decision_ids,
         max(decision)               AS decision,
         max(refund_rule_id)         AS refund_rule_id
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND (event_id IN (SELECT event_id FROM ev) OR correlation_id LIKE '{run}-%')
  GROUP BY 1
)
SELECT coalesce(ev.event_id, dc.event_id) AS event_id,
       ev.pnr,
       coalesce(ev.archived, 0)           AS archived,
       coalesce(dc.decided, 0)            AS decided,
       dc.decision,
       dc.refund_rule_id,
       CASE WHEN ev.event_id IS NULL THEN 'EXTRA'
            WHEN dc.event_id IS NULL THEN 'MISSING'
            WHEN dc.decided > 1 OR dc.decision_ids > 1 THEN 'OVERLAP'
            ELSE 'OK' END                 AS status
FROM ev
FULL OUTER JOIN dc ON ev.event_id = dc.event_id
ORDER BY status, event_id
