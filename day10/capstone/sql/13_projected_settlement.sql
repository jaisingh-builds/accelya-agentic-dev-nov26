WITH issued AS (
    SELECT DISTINCT pnr, ticket_number, currency, fare_amount
    FROM curated_tickets WHERE strpos(source_key, '{run}.csv') > 0
), decided AS (
    SELECT DISTINCT ticket_number, currency, decision, refund_rule_id, refund_amount
    FROM decisions WHERE starts_with(correlation_id, '{run}-')
)
SELECT t.pnr, t.ticket_number, t.currency, t.fare_amount, d.decision, d.refund_rule_id,
       CASE WHEN d.decision = 'APPROVE' THEN cast(d.refund_amount AS decimal(12,2)) ELSE DECIMAL '0.00' END AS approved_refund,
       t.fare_amount - CASE WHEN d.decision = 'APPROVE' THEN cast(d.refund_amount AS decimal(12,2)) ELSE DECIMAL '0.00' END AS projected_net,
       CASE WHEN d.decision = 'MANUAL_REVIEW' THEN 'OPEN_REVIEW' WHEN d.decision IS NULL THEN 'UNDECIDED' ELSE 'DECIDED' END AS status
FROM issued t LEFT JOIN decided d ON t.ticket_number = d.ticket_number AND t.currency = d.currency
ORDER BY t.ticket_number
