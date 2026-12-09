WITH expected AS (
    SELECT DISTINCT json_extract_scalar(body, '$.ticket_number') AS ticket_number,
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
), settlement AS (
    SELECT e.ticket_number, e.currency, i.fare_amount,
           coalesce(r.approved_refund, decimal '0.00') AS approved_refund,
           coalesce(r.awaiting_review, 0) AS awaiting_review,
           CASE WHEN i.issued_rows = 1 AND i.fare_amount > decimal '0.00' AND r.decision_count > 0
                      AND r.invalid_refunds = 0 AND coalesce(r.approved_refund, decimal '0.00') <= i.fare_amount
                THEN i.fare_amount - coalesce(r.approved_refund, decimal '0.00') END AS projected_net
    FROM expected e
    LEFT JOIN issued i ON e.ticket_number = i.ticket_number AND e.currency = i.currency
    LEFT JOIN refunds r ON e.ticket_number = r.ticket_number AND e.currency = r.currency
)
SELECT currency, count(*) AS tickets,
       CASE WHEN count_if(projected_net IS NULL) = 0 THEN sum(fare_amount) END AS gross_fare,
       CASE WHEN count_if(projected_net IS NULL) = 0 THEN sum(approved_refund) END AS approved_refunds,
       CASE WHEN count_if(projected_net IS NULL) = 0 THEN sum(projected_net) END AS projected_net,
       sum(awaiting_review) AS awaiting_review,
       count_if(projected_net IS NULL) AS unresolved_tickets,
       CASE WHEN count_if(projected_net IS NULL) > 0 THEN 'INCOMPLETE'
            WHEN sum(awaiting_review) > 0 THEN 'PROJECTED_WITH_OPEN_REVIEWS'
            ELSE 'PROJECTED' END AS status
FROM settlement GROUP BY currency ORDER BY currency;
