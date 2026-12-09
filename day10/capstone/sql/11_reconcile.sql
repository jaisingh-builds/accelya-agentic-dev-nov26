-- R3: every event ID of the run accounted for, matched BY ID (not by count).
--   sent    = what the queue delivered to the decider (the archive, step 5a; replays add deliveries, not IDs)
--   decided = the stored decision records (step 5g; a re-emit repeats a decision_id, it does not add one)
-- status: OK (one decision) | MISSING (archived, no decision: look in the DLQ / still in flight) |
--         EXTRA (a decision with no archived event) | OVERLAP (more than one decision_id, e.g. an R-CONFLICT)
-- Run: python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run $L-d10-001
-- ingest_dt >= '2026-12-01' prunes the projected partitions (the course runs are all after that date).
WITH sent AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         count(DISTINCT message_id)              AS messages
  FROM archive
  WHERE ingest_dt >= '2026-12-01'
    AND regexp_like(json_extract_scalar(body, '$.event_id'), '^{run}-[A-Z0-9]{6}$')
  GROUP BY 1
),
decided AS (
  SELECT event_id,
         count(DISTINCT decision_id)                                        AS decisions,
         count(*)                                                           AS records,
         array_join(array_agg(DISTINCT decision || ' ' || refund_rule_id), ', ') AS outcome
  FROM decisions
  WHERE ingest_dt >= '2026-12-01'
    AND regexp_like(event_id, '^{run}-[A-Z0-9]{6}$')
  GROUP BY 1
)
SELECT coalesce(s.event_id, d.event_id) AS event_id,
       coalesce(s.messages, 0)          AS messages,
       coalesce(d.decisions, 0)         AS decisions,
       coalesce(d.records, 0)           AS records,
       d.outcome,
       CASE WHEN s.event_id IS NULL THEN 'EXTRA'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN d.decisions > 1    THEN 'OVERLAP'
            ELSE 'OK' END               AS status
FROM sent s
FULL OUTER JOIN decided d ON s.event_id = d.event_id
ORDER BY status, event_id
