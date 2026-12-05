-- HITL: every refund a person still has to decide (MANUAL_REVIEW) for this run, and why it was held.
--   R-HIGHVALUE (over the threshold) | R-RISK / R-RISKHIGH (the model) | R-NOMODEL (no model answer in time) | R-FAREMISMATCH ...
-- run:  python3 day10/scripts/athena10.py day10/capstone/sql/15_open_reviews.sql --run $L-d10-001
SELECT event_id, pnr, ticket_number, refund_rule_id, CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount, currency
FROM decisions
WHERE correlation_id LIKE '{run}-%' AND decision = 'MANUAL_REVIEW'
ORDER BY refund_rule_id, event_id
