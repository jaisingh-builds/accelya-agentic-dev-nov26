WITH received AS (
    SELECT json_extract_scalar(body, '$.event_id') AS event_id, count(*) AS receipts
    FROM archive WHERE starts_with(correlation_id, '{run}-')
    GROUP BY 1
), emitted AS (
    SELECT event_id, count(*) AS emissions, count(DISTINCT decision_id) AS decision_ids,
           count(DISTINCT concat(decision, '|', refund_rule_id, '|', refund_amount, '|', ticket_number)) AS variants
    FROM decisions WHERE starts_with(correlation_id, '{run}-')
    GROUP BY 1
)
SELECT coalesce(r.event_id, d.event_id) AS event_id, coalesce(receipts, 0) AS receipts,
       coalesce(emissions, 0) AS emissions,
       CASE WHEN r.event_id IS NULL THEN 'EXTRA'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN decision_ids <> 1 OR variants <> 1 THEN 'OVERLAP'
            WHEN emissions <> 1 THEN 'DUPLICATE_EMISSION'
            ELSE 'OK' END AS status
FROM received r FULL OUTER JOIN emitted d ON r.event_id = d.event_id
ORDER BY 1
