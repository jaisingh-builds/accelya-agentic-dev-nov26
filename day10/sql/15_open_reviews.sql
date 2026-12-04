-- H2 open reviews for the run: every MANUAL_REVIEW decision, why, and since which day it is waiting.
-- In production this runs daily over everything and lists items older than 24 h for the team lead.
SELECT DISTINCT d.ingest_dt AS waiting_since, d.pnr, d.ticket_number, d.refund_rule_id, d.currency, t.fare_amount
FROM decisions d
LEFT JOIN curated_tickets t ON t.ticket_number = d.ticket_number
WHERE d.decision = 'MANUAL_REVIEW' AND d.correlation_id LIKE '{run}-%' AND d.ingest_dt >= date_format(current_date - interval '1' day, '%Y-%m-%d')
ORDER BY waiting_since, d.pnr
