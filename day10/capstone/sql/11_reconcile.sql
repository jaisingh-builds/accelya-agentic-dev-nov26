-- R3: every event ID of the run accounted for, matched BY ID (not by count).
-- archive   = every event the queue received for this run (replays included: same event_id, new message_id)
-- decisions = every stored decision for this run
-- status:  OK       received, exactly one decision
--          MISSING  received, no decision (DLQ? still in flight? -> bash day9/scripts/queues.sh)
--          EXTRA    a decision with no archived event (should be impossible)
--          OVERLAP  more than one decision for one event_id (idempotency broken)
WITH received AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         json_extract_scalar(body, '$.pnr')      AS pnr,
         count(*)                                AS deliveries
  FROM archive
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY 1, 2
),
decided AS (
  SELECT event_id, pnr,
         count(DISTINCT decision_id)             AS decisions,
         array_join(array_agg(DISTINCT decision || ' ' || refund_rule_id), ', ') AS outcome
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
  GROUP BY 1, 2
)
SELECT coalesce(r.event_id, d.event_id) AS event_id,
       coalesce(r.pnr, d.pnr)           AS pnr,
       coalesce(r.deliveries, 0)        AS deliveries,
       coalesce(d.decisions, 0)         AS decisions,
       d.outcome,
       CASE WHEN r.event_id IS NULL THEN 'EXTRA'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN d.decisions > 1    THEN 'OVERLAP'
            ELSE 'OK' END               AS status
FROM received r
FULL OUTER JOIN decided d ON r.event_id = d.event_id
ORDER BY status DESC, event_id
