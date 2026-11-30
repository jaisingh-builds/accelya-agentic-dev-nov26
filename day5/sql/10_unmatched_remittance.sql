-- Lab 4 (you write this, with your assistant): UNMATCHED REMITTANCE for settlement 2026-11-27.
-- A remittance line is unmatched when
--   (a) no curated ticket has its ticket_number          -> reason 'UNKNOWN_TICKET'
--   (b) the ticket exists but remitted_amount <> fare_amount -> reason 'AMOUNT_MISMATCH'
-- Output columns, in this order:
--   ticket_number, agency_iata, remitted_amount, fare_amount (NULL when unknown), reason
-- ORDER BY ticket_number. Tables: remittance, ticket_issue. Check: python3 day5/scripts/check_recon.py
-- Money stays decimal(12,2) on both sides: compared directly, never through double or round().
SELECT
  r.ticket_number,
  r.agency_iata,
  r.remitted_amount,
  t.fare_amount,
  CASE
    WHEN t.ticket_number IS NULL THEN 'UNKNOWN_TICKET'
    ELSE 'AMOUNT_MISMATCH'
  END AS reason
FROM remittance r
LEFT JOIN ticket_issue t
  ON t.ticket_number = r.ticket_number
WHERE t.ticket_number IS NULL
   OR r.remitted_amount <> t.fare_amount
ORDER BY r.ticket_number
