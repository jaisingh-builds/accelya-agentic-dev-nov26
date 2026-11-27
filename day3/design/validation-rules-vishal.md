# M3 Lab 2 - validation rule design (paper first)

**Learner:** `vishal`   **File:** `day3/data/ticket_issue_AI_2026-11-25.csv` (synthetic)

Design every rule on paper **before** you write JSON. One row per rule. Use the five outline areas first,
then add anything else the file needs. Categories: `required` · `format` · `referential` · `business` · `late` · `duplicate`.
Routes: `quarantine` (→ `quarantine/<category>/`) · `flag` (→ `validated/` with a flag) · `skip` (not written, counted).

| Rule id | Area | Field | Check (plain English) | Category | Route | Why (one line) |
|---|---|---|---|---|---|---|
| R-01 | all | all 9 columns | must not be empty | required | quarantine | nothing to settle or trace without them |
| R-02 | PNR | pnr | exactly 6 upper-case letters/digits | format | quarantine | a short or lower-case PNR (`AB12C`, `ab12cd`) can't be matched to a booking |
| R-03 | airline code | airline_code | 2 characters, letters or digits eg. BA,6E | format | quarantine | the 2-char IATA code is the key to the airline's settlement account |
| R-04 | airline code | airline_code | must be in `ref/airlines.json` | referential | quarantine | an unknown carrier has no ticket prefix and no one to settle with |
| R-05 | fare class | fare_class | exactly 1 upper-case letter A–Z (no auto-fixing `k` → `K`) | format | quarantine | guessing the class could change the fare and the settlement |
| R-06 | fare class | fare_class | must be in `ref/fare_classes.json` | referential | quarantine | an unpublished class can't be mapped to a cabin or fare rule |
| R-07 | OD pair | od_pair | `AAA-BBB`: 3 upper-case letters, hyphen, 3 upper-case letters | format | quarantine | origin and destination can't be split reliably otherwise |
| R-08 | OD pair | od_pair | both airports must be in `ref/airports.json` | referential | quarantine | an unknown airport (e.g. `XYZ`) means the routing can't be priced or prorated |
| R-09 | OD pair | od_pair | origin must differ from destination | business | quarantine | `BOM-BOM` isn't a journey, so the ticket is wrong |
| R-10 | fare break | fare_amount | a number with at most 2 decimal places | format | quarantine | INR is settled to 2 decimals; rounding `4520.555` silently changes money |
| R-11 | fare break | fare_amount | must be greater than 0 | business | quarantine | a negative fare on an issue file is a refund or an error, not a sale |
| R-12 | fare break | currency | must be in `ref/currencies.json` (ISO 4217) | referential | quarantine | the amount can't be settled in a currency that doesn't exist (`INX`) |
| R-13 | ticket | ticket_number | `NNN-NNNNNNNNNN` (3 digits, hyphen, 10 digits) | format | quarantine | the ticket can't be traced or reconciled without a full 13-digit number |
| R-14 | ticket | ticket_number | the 3-digit prefix must be the airline's `ticket_prefix` (AI → `098`) in `ref/airlines.json` | referential | quarantine | a `125-` ticket on an AI file belongs to BA's accounting, not AI's |
| R-15 | issue date | issue_date | ISO date `YYYY-MM-DD` that parses (no `25/11/2026`) | format | quarantine | `dd/mm` vs `mm/dd` is ambiguous, so no guessing |
| R-16 | issue date | issue_date | on or before the file's business date | business | quarantine | a ticket can't be issued after the file that reports it |
| R-17 | issue date | issue_date | no more than 30 days before the file's business date | late | flag | the sale is real and must be settled, but someone should look at why it's late |
| R-18 | agency | agency_iata | exactly 8 digits | format | quarantine | the commission and the agency's settlement account depend on a valid IATA number |
| R-19 | ticket | ticket_number | seen earlier in this file | duplicate | skip | the first copy is already accepted, so a second would double-settle; the manifest counts it |
| F-01 | whole file | header | columns exactly as agreed: `pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata` | schema | quarantine whole file | a renamed column breaks every record, not just one |

## Three routing decisions to justify (one or two lines each)

1. **Late ticket** (valid, issued 56 days before the file date): quarantine or flag? Why?
2. **Duplicate ticket in the same file**: quarantine or skip? What must the manifest show?
3. **Header renamed** (`currency` → `fare_currency`): reject one record, or the whole file? Why?

## Dates

Which date do your date rules compare against: today's date, or the file's business date? What happens on a rerun next month?
