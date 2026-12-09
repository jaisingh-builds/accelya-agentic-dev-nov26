WITH issued AS (
    SELECT ticket_number, currency, count(*) AS issued_rows,
           min(fare_amount) AS fare_amount
    FROM curated_tickets
    WHERE substr(source_key, -length('_{run}.csv')) = '_{run}.csv'
    GROUP BY ticket_number, currency
), approved AS (
    SELECT DISTINCT decision_id, event_id, ticket_number, currency,
           try_cast(refund_amount AS decimal(12,2)) AS refund_amount
    FROM decisions
    WHERE decision = 'APPROVE'
), totals AS (
    SELECT i.ticket_number, i.currency, i.issued_rows, i.fare_amount,
           coalesce(sum(a.refund_amount), decimal '0.00') AS approved_refund,
           count_if(a.decision_id IS NOT NULL AND a.refund_amount IS NULL) AS invalid_amounts,
           count_if(a.refund_amount < decimal '0.00') AS negative_refunds
    FROM issued i LEFT JOIN approved a ON a.ticket_number = i.ticket_number AND a.currency = i.currency
    GROUP BY i.ticket_number, i.currency, i.issued_rows, i.fare_amount
), wrong_currency AS (
    SELECT a.ticket_number, a.currency, i.issued_rows, i.fare_amount,
           a.refund_amount AS approved_refund, 0 AS invalid_amounts, 0 AS negative_refunds
    FROM approved a JOIN issued i ON a.ticket_number = i.ticket_number AND a.currency <> i.currency
)
SELECT *, 'INVALID_OR_OVER_REFUND' AS status FROM totals
WHERE approved_refund > fare_amount OR fare_amount IS NULL OR fare_amount <= decimal '0.00'
   OR issued_rows <> 1 OR invalid_amounts > 0 OR negative_refunds > 0
UNION ALL
SELECT *, 'CURRENCY_MISMATCH' AS status FROM wrong_currency;
