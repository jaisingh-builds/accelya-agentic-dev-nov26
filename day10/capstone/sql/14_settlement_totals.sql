WITH issued AS (
    SELECT DISTINCT ticket_number, currency, fare_amount
    FROM curated_tickets WHERE strpos(source_key, '{run}.csv') > 0
), decided AS (
    SELECT DISTINCT ticket_number, currency, decision, refund_amount
    FROM decisions WHERE starts_with(correlation_id, '{run}-')
), settled AS (
    SELECT t.currency, t.fare_amount, d.decision,
           CASE WHEN d.decision = 'APPROVE' THEN cast(d.refund_amount AS decimal(12,2)) ELSE DECIMAL '0.00' END AS approved_refund
    FROM issued t LEFT JOIN decided d ON t.ticket_number = d.ticket_number AND t.currency = d.currency
)
SELECT currency, count(*) AS tickets, sum(fare_amount) AS gross, sum(approved_refund) AS approved_refunds,
       sum(fare_amount - approved_refund) AS projected_net,
       count_if(decision = 'MANUAL_REVIEW') AS awaiting_review, count_if(decision IS NULL) AS undecided
FROM settled GROUP BY currency ORDER BY currency
