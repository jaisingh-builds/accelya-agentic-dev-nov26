-- R3: every event ID of the run, matched BY ID (never by count) between what the queue received (archive) and what the
-- decider stored (decisions). One row per event_id. Run: python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run $L-d10-001
--   OK        received, exactly one decision (decision_id = event_id); replays and re-emits of the SAME record are fine
--   MISSING   received, no decision: in flight, or in the DLQ (bash day9/scripts/queues.sh) - explain it
--   EXTRA     a decision for an event_id the archive never received for this run
--   OVERLAP   more than one distinct outcome for one event_id (e.g. an R-CONFLICT next to the original decision)
-- received > 1 means the same event_id reached the queue more than once (a replay): still ONE decision is the standard.
WITH received AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         arbitrary(json_extract_scalar(body, '$.pnr')) AS pnr,
         arbitrary(json_extract_scalar(body, '$.ticket_number')) AS ticket_number,
         count(*) AS received
  FROM archive
  WHERE correlation_id LIKE '{run}-%'
    AND json_extract_scalar(body, '$.event_id') IS NOT NULL
  GROUP BY 1
),
decided AS (
  SELECT event_id,
         count(*) AS decision_records,
         count(DISTINCT decision_id || '|' || decision || '|' || refund_rule_id || '|' || refund_amount) AS outcomes,
         array_join(array_agg(DISTINCT decision || ' ' || refund_rule_id), ', ') AS decided_as
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
     OR event_id IN (SELECT event_id FROM received)
  GROUP BY event_id
)
SELECT coalesce(r.event_id, d.event_id) AS event_id,
       r.pnr,
       r.ticket_number,
       coalesce(r.received, 0) AS received,
       coalesce(d.decision_records, 0) AS decision_records,
       d.decided_as,
       CASE WHEN r.event_id IS NULL THEN 'EXTRA'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN d.outcomes > 1 THEN 'OVERLAP'
            ELSE 'OK' END AS status
FROM received r
FULL OUTER JOIN decided d ON d.event_id = r.event_id
ORDER BY CASE WHEN r.event_id IS NULL OR d.event_id IS NULL OR d.outcomes > 1 THEN 0 ELSE 1 END,
         coalesce(r.event_id, d.event_id)
