-- Lab 4 (you write this, with your assistant): the SETTLEMENT RECONCILIATION view.
-- One row per ticket_number seen on EITHER side (tickets and remittance), with
--   ticket_number, airline_code, agency_iata, settlement_date, fare_amount, remitted_amount, status
-- status, checked in this order:
--   'UNKNOWN_TICKET'      remitted, but no such ticket in ticket_issue
--   'AMOUNT_MISMATCH'     remitted, but remitted_amount <> fare_amount
--   'MATCHED'             remitted, same amount (also when it was paid before it was due)
--   'NOT_DUE'             not remitted, and the ticket settles after the lab cut-off
--   'MISSING_REMITTANCE'  not remitted, and it was due on or before the lab cut-off
-- Lab cut-off = the latest remittance_date in the remittance table. Don't hard-code 2026-11-27.
-- Fixture assumption: ticket_number is unique on each side (606 tickets, 356 remittance lines),
-- so the FULL OUTER JOIN gives 608 rows: 606 tickets + 2 remittance-only lines. Module 10 reuses this view.
CREATE OR REPLACE VIEW settlement_recon AS
WITH cutoff AS (
    -- Dynamic lab cut-off: latest remittance date actually present in the table.
    SELECT MAX(remittance_date) AS cutoff_date
    FROM   remittance
)
SELECT
    COALESCE(t.ticket_number,  r.ticket_number)  AS ticket_number,
    COALESCE(t.airline_code,   r.airline_code)   AS airline_code,
    COALESCE(t.agency_iata,    r.agency_iata)    AS agency_iata,
    t.settlement_date,
    t.fare_amount,
    r.remitted_amount,
    CASE
        -- Remittance exists but no matching ticket in ticket_issue
        WHEN r.ticket_number IS NOT NULL AND t.ticket_number IS NULL
            THEN 'UNKNOWN_TICKET'
        -- Remittance exists, ticket exists, but amounts differ
        WHEN r.ticket_number IS NOT NULL AND t.ticket_number IS NOT NULL
             AND r.remitted_amount <> t.fare_amount
            THEN 'AMOUNT_MISMATCH'
        -- Remittance exists, ticket exists, amounts match
        WHEN r.ticket_number IS NOT NULL AND t.ticket_number IS NOT NULL
             AND r.remitted_amount = t.fare_amount
            THEN 'MATCHED'
        -- No remittance, ticket settles after the cut-off date
        WHEN r.ticket_number IS NULL
             AND t.settlement_date > (SELECT cutoff_date FROM cutoff)
            THEN 'NOT_DUE'
        -- No remittance, ticket was due on or before the cut-off date
        ELSE 'MISSING_REMITTANCE'
    END AS status
FROM       ticket_issue  t
FULL OUTER JOIN remittance   r
    ON  r.ticket_number = t.ticket_number
