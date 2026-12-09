-- R3: every event ID of the run accounted for, matched BY ID (not by count).
-- archive   = every event the queue received for this run (replays included: same event_id, new message_id)
-- decisions = every stored decision for this run
-- status:  OK       received, exactly one decision
--          MISSING  received, no decision (DLQ? still in flight? -> bash day9/scripts/queues.sh)
--          EXTRA    a decision with no archived event (should be impossible)
--          OVERLAP  more than one DIFFERENT decision for one event_id (idempotency broken; REFERENCE_ARCHITECTURE §9.3)
-- decision_id = event_id (§6 step 5g) and Firehose is at-least-once (hop 6), so counting decision_id or rows can't
-- see an overlap: a duplicate line is identical by design. "Different" = a distinct (decision, rule, amount).
-- Window: the last 14 days of ingest_dt partitions (partition projection prunes the rest), so the scan is bounded by
-- the window, not by the history. Reconciling a run older than 14 days: widen INTERVAL in both CTEs.
WITH received AS (
  SELECT json_extract_scalar(body, '$.event_id') AS event_id,
         json_extract_scalar(body, '$.pnr')      AS pnr,
         count(*)                                AS deliveries
  FROM archive
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
  GROUP BY 1, 2
),
decided AS (
  SELECT event_id, pnr,
         count(DISTINCT decision || '|' || refund_rule_id || '|' || refund_amount) AS decisions,
         array_join(array_agg(DISTINCT decision || ' ' || refund_rule_id), ', ') AS outcome
  FROM decisions
  WHERE correlation_id LIKE '{run}-%'
    AND ingest_dt >= date_format(current_date - INTERVAL '14' DAY, '%Y-%m-%d')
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
