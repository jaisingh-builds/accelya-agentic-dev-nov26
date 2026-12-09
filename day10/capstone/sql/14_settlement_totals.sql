WITH issued AS (
    SELECT DISTINCT pnr, ticket_number, currency, fare_amount
    FROM curated_tickets WHERE strpos(source_key, '{run}.csv') > 0
), copies AS (
    SELECT DISTINCT decision_id, event_id, pnr, ticket_number, currency, cancellation_timestamp,
           decision, refund_rule_id, refund_amount, try_cast(refund_amount AS decimal(12,2)) AS amount
    FROM decisions
    WHERE starts_with(correlation_id, '{run}-') AND decision_id = event_id
), event_quality AS (
    SELECT event_id, count(*) AS variants FROM copies GROUP BY event_id
), bad_tickets AS (
    SELECT DISTINCT p.ticket_number
    FROM copies p JOIN event_quality q ON p.event_id = q.event_id
    WHERE q.variants <> 1 OR p.amount IS NULL OR p.amount < DECIMAL '0.00'
       OR p.decision NOT IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
       OR NOT EXISTS (SELECT 1 FROM issued t WHERE t.ticket_number = p.ticket_number AND t.currency = p.currency)
), valid AS (
    SELECT p.* FROM copies p JOIN event_quality q ON p.event_id = q.event_id
    WHERE q.variants = 1 AND p.amount IS NOT NULL AND p.amount >= DECIMAL '0.00'
), approved AS (
    SELECT ticket_number, currency,
           sum(CASE WHEN decision = 'APPROVE' THEN amount ELSE DECIMAL '0.00' END) AS approved_refund
    FROM valid GROUP BY ticket_number, currency
), ranked AS (
    SELECT p.*, row_number() OVER (
        PARTITION BY ticket_number, currency ORDER BY cancellation_timestamp DESC, event_id DESC) AS position
    FROM valid p WHERE refund_rule_id NOT IN ('R-STALE', 'R-DUPREFUND', 'R-DUPPENDING', 'R-DECIDED')
), settled AS (
    SELECT t.*, s.event_id, s.decision, s.refund_rule_id, s.amount AS proposed_refund,
           coalesce(a.approved_refund, DECIMAL '0.00') AS approved_refund,
           CASE WHEN b.ticket_number IS NOT NULL OR coalesce(a.approved_refund, DECIMAL '0.00') > t.fare_amount THEN 'DATA_ERROR'
                WHEN s.event_id IS NULL THEN 'UNDECIDED'
                WHEN s.decision = 'MANUAL_REVIEW' THEN 'OPEN_REVIEW' ELSE 'DECIDED' END AS status
    FROM issued t
    LEFT JOIN approved a ON t.ticket_number = a.ticket_number AND t.currency = a.currency
    LEFT JOIN ranked s ON t.ticket_number = s.ticket_number AND t.currency = s.currency AND s.position = 1
    LEFT JOIN bad_tickets b ON t.ticket_number = b.ticket_number
)
SELECT currency, count(*) AS tickets, sum(fare_amount) AS gross,
       CASE WHEN count_if(status = 'DATA_ERROR') > 0 THEN cast(NULL AS decimal(12,2)) ELSE sum(approved_refund) END AS approved_refunds,
       CASE WHEN count_if(status = 'DATA_ERROR') > 0 THEN cast(NULL AS decimal(12,2)) ELSE sum(fare_amount - approved_refund) END AS projected_net,
       count_if(status = 'OPEN_REVIEW') AS awaiting_review, count_if(status = 'UNDECIDED') AS undecided,
       count_if(status = 'DATA_ERROR') AS data_errors
FROM settled GROUP BY currency ORDER BY currency
