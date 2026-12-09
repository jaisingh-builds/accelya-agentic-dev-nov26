SELECT DISTINCT decision_id, event_id, pnr, ticket_number, currency, refund_rule_id
FROM decisions
WHERE starts_with(correlation_id, '{run}-') AND decision = 'MANUAL_REVIEW'
ORDER BY ticket_number, event_id;
