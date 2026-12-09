-- R3: every event ID of the run, matched BY ID (not by count): archived on the way in, decided on the way out.
--   OK       archived and decided exactly once
--   MISSING  archived but no decision yet: in flight, on the DLQ (bash day9/scripts/queues.sh) or held back; say which
--   EXTRA    decided but never archived: should be impossible, the decider archives before it decides
--   OVERLAP  decided more than once: a second decision record for one event (for example R-CONFLICT)
-- Originals only (correlation_id without the -replay suffix): a replay archives the same event again by design.
-- Firehose flushes every 60 s: run this a minute or two after the POSTs, and again if anything is MISSING.
WITH sent AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id, count(*) AS archived
  FROM archive
  WHERE correlation_id LIKE '{run}-%' AND correlation_id NOT LIKE '%-replay'
    AND ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
  GROUP BY 1
), decided AS (
  SELECT event_id, count(*) AS decisions
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= CAST(date_add('day', -2, current_date) AS VARCHAR)
  GROUP BY 1
)
SELECT coalesce(s.event_id, d.event_id) AS event_id,
       coalesce(s.archived, 0) AS archived,
       coalesce(d.decisions, 0) AS decisions,
       CASE WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN s.event_id IS NULL THEN 'EXTRA'
            WHEN d.decisions > 1 THEN 'OVERLAP'
            ELSE 'OK' END AS status
FROM sent s FULL OUTER JOIN decided d ON s.event_id = d.event_id
ORDER BY 1
