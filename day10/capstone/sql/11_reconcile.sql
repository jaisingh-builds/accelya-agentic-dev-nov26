WITH received AS (
    SELECT json_extract_scalar(body, '$.event_id') AS event_id,
           count(*) AS deliveries,
           count(DISTINCT body) AS payload_variants
    FROM archive
    WHERE starts_with(correlation_id, '{run}-')
    GROUP BY 1
), decided AS (
    SELECT event_id, count(*) AS publications,
           count(DISTINCT decision_id) AS decision_ids,
           count(DISTINCT concat(coalesce(decision, 'NULL'), '|', coalesce(refund_rule_id, 'NULL'), '|',
                                 coalesce(refund_amount, 'NULL'), '|', coalesce(ticket_number, 'NULL'), '|',
                                 coalesce(currency, 'NULL'))) AS outcome_variants
    FROM decisions
    WHERE starts_with(correlation_id, '{run}-')
    GROUP BY event_id
)
SELECT coalesce(r.event_id, d.event_id) AS event_id,
       coalesce(deliveries, 0) AS deliveries,
       coalesce(publications, 0) AS publications,
       coalesce(decision_ids, 0) AS decision_ids,
       CASE WHEN r.event_id IS NULL THEN 'EXTRA_OR_INVALID_ID'
            WHEN d.event_id IS NULL THEN 'MISSING'
            WHEN payload_variants <> 1 OR decision_ids <> 1 OR outcome_variants <> 1 THEN 'OVERLAP'
            ELSE 'OK' END AS status
FROM received r FULL OUTER JOIN decided d ON r.event_id = d.event_id
ORDER BY event_id;
