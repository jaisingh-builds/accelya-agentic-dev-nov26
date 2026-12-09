-- R3: every event ID of the run accounted for, matched BY ID (never by count).
-- received = what the queue delivered to the decider (archive, originals AND replays, deduped by message_id)
-- decided  = what the decider stored (decisions, deduped: Firehose is at-least-once)
-- status   OK        received, exactly one terminal decision, never two different answers
--          MISSING   received, no decision: DLQ (bash day9/scripts/queues.sh), in flight, or the 60 s Firehose buffer
--          EXTRA     a decision for this run with no archived event
--          OVERLAP   one event_id, two different (decision, rule, amount): a replay decided differently
--          CONFLICT  same event_id, different payload: R-CONFLICT, a person decides (explained, not lost)
WITH received AS (
  SELECT json_extract_scalar(body, '$.event_id')   AS event_id,
         arbitrary(json_extract_scalar(body, '$.pnr')) AS pnr,
         count(DISTINCT message_id)                AS deliveries,
         count(DISTINCT body)                      AS payloads
  FROM archive
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND correlation_id LIKE '{run}-%'
  GROUP BY 1
),
decided_raw AS (
  SELECT DISTINCT decision_id, event_id, decision, refund_rule_id, refund_amount
  FROM decisions
  WHERE ingest_dt >= date_format(current_date - INTERVAL '7' DAY, '%Y-%m-%d')
    AND (correlation_id LIKE '{run}-%' OR event_id IN (SELECT event_id FROM received))
),
decided AS (
  SELECT event_id,
         count(DISTINCT CASE WHEN decision_id = event_id THEN decision_id END)                  AS terminal,
         count(DISTINCT CASE WHEN decision_id = event_id
                             THEN decision || '|' || refund_rule_id || '|' || refund_amount END) AS answers,
         count(CASE WHEN refund_rule_id = 'R-CONFLICT' THEN 1 END)                              AS conflicts,
         max(CASE WHEN decision_id = event_id THEN decision END)                                AS decision,
         max(CASE WHEN decision_id = event_id THEN refund_rule_id END)                          AS refund_rule_id
  FROM decided_raw
  GROUP BY event_id
)
SELECT coalesce(r.event_id, d.event_id) AS event_id,
       r.pnr,
       coalesce(r.deliveries, 0)        AS deliveries,
       coalesce(d.terminal, 0)          AS decisions,
       d.decision,
       d.refund_rule_id,
       CASE WHEN r.event_id IS NULL                       THEN 'EXTRA'
            WHEN d.event_id IS NULL
                 OR (d.terminal = 0 AND d.conflicts = 0)  THEN 'MISSING'
            WHEN d.answers > 1                            THEN 'OVERLAP'
            WHEN d.conflicts > 0 OR r.payloads > 1        THEN 'CONFLICT'
            ELSE 'OK' END                 AS status
FROM received r
FULL OUTER JOIN decided d ON d.event_id = r.event_id
ORDER BY status DESC, event_id
