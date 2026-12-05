-- R3: every event ID of the run is decided exactly once, matched BY ID, not by count.
--   sent = the event IDs the queue received (archive, step 5a), original sends only (replays carry <run>-replay-<PNR>)
--   dec  = how many decision records exist per event ID (step 5g)
--   OK = sent and decided once | MISSING = sent, no decision yet (in flight? DLQ? see day9/scripts/queues.sh)
--   OVERLAP = decided more than once | EXTRA = decided but never seen in the archive
-- run:  python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run $L-d10-001
WITH sent AS (
  SELECT DISTINCT json_extract_scalar(body, '$.event_id') AS event_id
  FROM archive
  WHERE correlation_id LIKE '{run}-%' AND correlation_id NOT LIKE '{run}-replay-%'
),
dec AS (
  SELECT event_id, count(*) AS decisions
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY event_id
)
SELECT coalesce(s.event_id, d.event_id) AS event_id,
       CASE WHEN s.event_id IS NULL THEN 'EXTRA'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN d.decisions > 1 THEN 'OVERLAP'
            ELSE 'OK' END AS status,
       coalesce(d.decisions, 0) AS decisions
FROM sent s
FULL OUTER JOIN dec d ON s.event_id = d.event_id
ORDER BY status DESC, event_id
