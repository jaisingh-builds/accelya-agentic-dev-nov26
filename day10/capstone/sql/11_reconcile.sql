-- R3: account for EVERY event ID of the run, matched by ID, never by count.
-- sent    = the event IDs the queue received (the archive: replays add lines, never new IDs)
-- decided = the decision records the decider emitted
-- OK = one decision; MISSING = received but no decision yet (in flight, or on the DLQ: bash day9/scripts/queues.sh);
-- OVERLAP = more than one decision for the ID; EXTRA = a decision whose event was never archived.
WITH sent AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id, count(*) AS received
  FROM archive
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
    AND json_extract_scalar(body, '$.event_id') IS NOT NULL
  GROUP BY 1
), decided AS (
  SELECT event_id, count(*) AS decisions, max(decision) AS decision, max(refund_rule_id) AS refund_rule_id
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= cast(date_add('day', -2, current_date) AS varchar)
    AND event_id IS NOT NULL
  GROUP BY 1
), joined AS (
  SELECT coalesce(s.event_id, d.event_id) AS event_id, s.received, d.decisions, d.decision, d.refund_rule_id,
         CASE WHEN s.event_id IS NULL THEN 'EXTRA'
              WHEN d.event_id IS NULL THEN 'MISSING'
              WHEN d.decisions > 1 THEN 'OVERLAP'
              ELSE 'OK' END AS status
  FROM sent s FULL OUTER JOIN decided d ON s.event_id = d.event_id
)
SELECT event_id, received, decisions, decision, refund_rule_id, status
FROM joined
ORDER BY CASE WHEN status = 'OK' THEN 1 ELSE 0 END, event_id
