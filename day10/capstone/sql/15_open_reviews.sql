SELECT DISTINCT pnr, ticket_number, currency, decision, refund_rule_id, refund_amount AS proposed_refund
FROM decisions
WHERE starts_with(correlation_id, '{run}-') AND decision = 'MANUAL_REVIEW'
ORDER BY ticket_number
