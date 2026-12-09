-- R3: every event ID of the run accounted for, matched BY ID (not by count).
-- sent      = distinct event_ids the queue received for this run (archive; replays share the event_id)
-- decided   = decision records for those event_ids, or carrying this run's correlation prefix
-- status    OK = decided exactly once · MISSING = sent, no decision (DLQ? in flight? -> day9/scripts/queues.sh)
--           EXTRA = decided, never sent in this run · OVERLAP = more than one decision record for one event_id
WITH sent AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         count(*)                                AS deliveries
  FROM archive
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY 1
),
decided AS (
  SELECT event_id,
         count(*)                                         AS records,
         array_join(array_agg(DISTINCT decision), ',')     AS decisions,
         array_join(array_agg(DISTINCT refund_rule_id), ',') AS rules
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
     OR event_id IN (SELECT event_id FROM sent)
  GROUP BY 1
)
SELECT coalesce(s.event_id, d.event_id) AS event_id,
       CASE WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN s.event_id IS NULL THEN 'EXTRA'
            WHEN d.records > 1     THEN 'OVERLAP'
            ELSE 'OK' END             AS status,
       coalesce(s.deliveries, 0)      AS deliveries,
       coalesce(d.records, 0)         AS decision_records,
       d.decisions,
       d.rules
FROM sent s
FULL OUTER JOIN decided d ON s.event_id = d.event_id
ORDER BY status, event_id
