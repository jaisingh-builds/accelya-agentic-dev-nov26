-- R4 / checklist row 11: the refunds waiting for a person (MANUAL_REVIEW), with why, oldest first.
-- These are the decisions the review inbox (SNS -> $INBOX) carried to a reviewer; none is paid until approved.
-- Run: python3 day10/scripts/athena10.py day10/capstone/sql/15_open_reviews.sql --run $L-d10-001
SELECT DISTINCT event_id, pnr, ticket_number, currency,
       CAST(refund_amount AS DECIMAL(12,2)) AS refund_amount,
       refund_rule_id,
       cancellation_timestamp,
       pins.model_version AS model_version
FROM decisions
WHERE ingest_dt >= '2026-12-01'
  AND regexp_like(event_id, '^{run}-[A-Z0-9]{6}$')
  AND decision = 'MANUAL_REVIEW'
ORDER BY cancellation_timestamp, event_id
