WITH expected AS (
    SELECT DISTINCT json_extract_scalar(body, '$.ticket_number') AS ticket_number,
           json_extract_scalar(body, '$.pnr') AS pnr,
           json_extract_scalar(body, '$.currency') AS currency
    FROM archive WHERE starts_with(correlation_id, '{run}-')
), issued AS (
    SELECT ticket_number, currency, count(*) AS issued_rows, min(fare_amount) AS fare_amount
    FROM curated_tickets
    WHERE substr(source_key, -length('_{run}.csv')) = '_{run}.csv'
    GROUP BY ticket_number, currency
), outcomes AS (
    SELECT DISTINCT decision_id, event_id, ticket_number, currency, decision,
           try_cast(refund_amount AS decimal(12,2)) AS refund_amount
    FROM decisions
), refunds AS (
    SELECT ticket_number, currency,
           sum(CASE WHEN decision = 'APPROVE' THEN refund_amount ELSE decimal '0.00' END) AS approved_refund,
           count_if(decision = 'MANUAL_REVIEW') AS awaiting_review,
           count_if(decision = 'APPROVE' AND (refund_amount IS NULL OR refund_amount < decimal '0.00')) AS invalid_refunds,
           count(*) AS decision_count
    FROM outcomes GROUP BY ticket_number, currency
)
SELECT e.ticket_number, e.pnr, e.currency, i.fare_amount AS gross_fare,
       coalesce(r.approved_refund, decimal '0.00') AS approved_refund,
       CASE WHEN i.issued_rows = 1 AND i.fare_amount > decimal '0.00' AND r.decision_count > 0
                  AND r.invalid_refunds = 0 AND coalesce(r.approved_refund, decimal '0.00') <= i.fare_amount
            THEN i.fare_amount - coalesce(r.approved_refund, decimal '0.00') END AS projected_net,
       coalesce(r.awaiting_review, 0) AS awaiting_review,
       CASE WHEN i.ticket_number IS NULL THEN 'MISSING_CURATED'
            WHEN i.issued_rows <> 1 THEN 'DUPLICATE_CURATED'
            WHEN i.fare_amount IS NULL OR i.fare_amount <= decimal '0.00' THEN 'INVALID_FARE'
            WHEN r.decision_count IS NULL THEN 'MISSING_DECISION'
            WHEN r.invalid_refunds > 0 THEN 'INVALID_REFUND'
            WHEN r.approved_refund > i.fare_amount THEN 'OVER_REFUND'
            WHEN r.awaiting_review > 0 THEN 'OPEN_REVIEW'
            ELSE 'PROJECTED' END AS status
FROM expected e
LEFT JOIN issued i ON e.ticket_number = i.ticket_number AND e.currency = i.currency
LEFT JOIN refunds r ON e.ticket_number = r.ticket_number AND e.currency = r.currency
ORDER BY e.ticket_number;
