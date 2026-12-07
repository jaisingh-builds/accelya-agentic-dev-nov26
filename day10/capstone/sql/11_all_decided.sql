-- R3: Account for every event ID in this run.
-- Every event_id archived must appear in decisions exactly once.
-- Healthy output: all rows show status=OK and decision_count=1
-- {run} is replaced by athena10.py with the actual run id.

WITH archive_events AS (
    SELECT
        json_extract_scalar(body, '$.event_id')      AS event_id,
        json_extract_scalar(body, '$.pnr')           AS pnr,
        json_extract_scalar(body, '$.ticket_number') AS ticket_number,
        correlation_id,
        message_id
    FROM archive
    WHERE correlation_id LIKE '{run}%'
      AND correlation_id NOT LIKE '{run}-replay%'
),
decided AS (
    SELECT
        event_id,
        COUNT(*)                                      AS decision_count,
        MAX(decision)                                 AS decision,
        MAX(refund_rule_id)                           AS refund_rule_id
    FROM decisions
    WHERE correlation_id LIKE '{run}%'
      AND decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
    GROUP BY event_id
)
SELECT
    a.event_id,
    a.pnr,
    a.ticket_number,
    COALESCE(d.decision_count, 0)  AS decision_count,
    COALESCE(d.decision,  'MISSING') AS decision,
    COALESCE(d.refund_rule_id, 'MISSING') AS refund_rule_id,
    CASE
        WHEN d.decision_count IS NULL THEN 'MISSING'
        WHEN d.decision_count  = 1    THEN 'OK'
        ELSE                               'OVERLAP'
    END                            AS status
FROM archive_events a
LEFT JOIN decided d ON a.event_id = d.event_id
ORDER BY a.event_id
