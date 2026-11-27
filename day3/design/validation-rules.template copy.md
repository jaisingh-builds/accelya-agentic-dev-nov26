# M3 Lab 2 - validation rule design (paper first)

**Learner:** `Akhil`   **File:** `day3/data/ticket_issue_AI_2026-11-25.csv` (synthetic)

Design every rule on paper **before** you write JSON. One row per rule. Use the five outline areas first,
then add anything else the file needs. Categories: `required` · `format` · `referential` · `business` · `late` · `duplicate`.
Routes: `quarantine` (→ `quarantine/<category>/`) · `flag` (→ `validated/` with a flag) · `skip` (not written, counted).

| Rule id | Area | Field | Check (plain English) | Category | Route | Why (one line) |
|---|---|---|---|---|---|---|
| R-01 | all | pnr, ticket_number | must not be empty | required | quarantine | nothing to settle or trace without them |
| R-02 | PNR | pnr | 6 upper-case letters/digits `^[A-Z0-9]{6}$` | format | quarantine | PNR is exactly 6 upper-case alphanumerics |
| R-03 | airline code | airline_code | 2 chars, upper letters/digits `^[A-Z0-9]{2}$` | format | quarantine | IATA airline code is 2 chars (digits allowed, e.g. 6E) |
| R-04 | airline code | airline_code | one of AI, BA, EK (airlines ref) | referential | quarantine | we only settle airlines we have a contract for |
| R-05 | fare class | fare_class | single upper-case letter `^[A-Z]$` | format | quarantine | a booking class is one upper-case letter |
| R-06 | fare class | fare_class | in the published fare_classes list | referential | quarantine | must be a class the airline actually publishes |
| R-07 | OD pair | od_pair | `^[A-Z]{3}-[A-Z]{3}$` (two 3-letter codes, hyphen) | format | quarantine | OD pair must be ORIG-DEST in IATA shape |
| R-08 | OD pair | od_pair | both airports in airports ref | referential | quarantine | we only accept known IATA airports |
| R-09 | OD pair | od_pair | origin != destination | business | quarantine | a ticket cannot depart and arrive at the same airport |
| R-10 | fare break | fare_amount | numeric, max 2 decimal places `^\d+(\.\d{1,2})?$` | format | quarantine | money carries at most 2 decimal places |
| R-11 | fare break | fare_amount | strictly greater than 0 | business | quarantine | a settleable fare must be positive |
| R-12 | fare break | currency | one of INR, USD, AED, GBP, EUR, SGD | referential | quarantine | must be an ISO 4217 code we accept |
| R-13 | ticket | ticket_number | `^\d{3}-\d{10}$` (3-digit prefix, hyphen, 10 digits) | format | quarantine | ticket number has a fixed accounting shape |
| R-14 | ticket | ticket_number | 3-digit prefix matches the airline's ticket_prefix | business | quarantine | 098 must be AI's ticket, not another carrier's |
| R-15 | issue date | issue_date | ISO `^\d{4}-\d{2}-\d{2}$` | format | quarantine | dates must be ISO to compare deterministically |
| R-16 | issue date | issue_date | not after the file's business date | business | quarantine | a ticket cannot be issued in the batch's future |
| R-17 | issue date | issue_date | not more than 30 days before the business date | late | flag | valid but stale; keep it and flag for review, don't reject |
| R-18 | agency | agency_iata | exactly 8 digits `^\d{8}$` | format | quarantine | agency IATA number is 8 digits |
| R-19 | ticket | ticket_number | seen earlier in this file | duplicate | skip | keep the first, skip and count the repeat |
| F-01 | whole file | header | 9 columns, exact names and order as agreed | schema | quarantine whole file | a renamed/missing column breaks every rule after it |

## Three routing decisions to justify (one or two lines each)

1. **Late ticket** (valid, issued 56 days before the file date): **flag** (R-17 -> `validated/` with a late flag).
   The data is correct and settleable; rejecting it would lose revenue, so we keep it and flag it for review
   rather than quarantine. (This is the single flagged row in the expected 42/42 result.)
2. **Duplicate ticket in the same file**: **skip** (R-19), keeping the first occurrence.
   The manifest must show `duplicates: 1` (and `dup_of` the first line) and still balance:
   `42 = 21 clean + 1 flagged + 19 quarantined + 1 duplicate skipped` - the repeat is counted, not silently dropped.
3. **Header renamed** (`currency` -> `fare_currency`): **reject the whole file** (F-01, `schema`).
   A renamed/missing column breaks every row rule after it, so failing fast on the whole file is safer and
   clearer than mis-mapping and quarantining 42 rows one by one.

## Dates

Date rules (R-16, R-17) compare against the **file's business date** parsed from the filename (`..._2026-11-25`),
**never today's date**. This keeps the pipeline deterministic: a rerun next month produces the exact same
routing for the same file, which is essential for auditable, replayable settlement.
