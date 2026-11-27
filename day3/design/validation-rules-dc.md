# M3 Lab 2 - validation rule design (paper first)

**Learner:** `dc`   **File:** `day3/data/ticket_issue_AI_2026-11-25.csv` (synthetic)

Design every rule on paper **before** you write JSON. One row per rule. Use the five outline areas first,
then add anything else the file needs. Categories: `required` · `format` · `referential` · `business` · `late` · `duplicate`.
Routes: `quarantine` (→ `quarantine/<category>/`) · `flag` (→ `validated/` with a flag) · `skip` (not written, counted).

Reference data: `day3/data/ref/` (airlines, airports, currencies, fare_classes). The business date comes from the file name (`_2026-11-25`).
Evaluation order (fixed by `classify.py`): file rules → required → format → referential → business → late → duplicate. The first failing quarantine rule decides the reason.

| Rule id | Area | Field | Check (plain English) | Category | Route | Why (one line) |
|---|---|---|---|---|---|---|
| R-01 | all | pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata | must not be empty | required | quarantine | nothing to settle or trace without them (lines 8, 24) |
| R-02 | PNR | pnr | exactly 6 upper-case letters/digits `^[A-Z0-9]{6}$` | format | quarantine | a PNR is a 6-char record locator; 5 chars or lower case is a corrupt key (lines 10, 31) |
| R-03 | airline code | airline_code | exactly 2 upper-case letters/digits `^[A-Z0-9]{2}$` | format | quarantine | IATA airline designators are 2 chars; `AIR` is malformed, not unknown (line 3) |
| R-04 | airline code | airline_code | must exist in `ref/airlines.json` | referential | quarantine | we can only settle airlines we have agreements and prefixes for (line 15: `XX`) |
| R-05 | fare class | fare_class | exactly 1 upper-case letter `^[A-Z]$` | format | quarantine | booking class is one letter; lower case means the source mangled it (line 28: `k`) |
| R-06 | fare class | fare_class | must exist in `ref/fare_classes.json` | referential | quarantine | a class the airline does not publish cannot be priced or audited (line 16: `R`) |
| R-07 | OD pair | od_pair | `AAA-BBB`, two 3-letter codes with a hyphen `^[A-Z]{3}-[A-Z]{3}$` | format | quarantine | proration and reporting split on the hyphen (line 32: `BOMDXB`) |
| R-08 | OD pair | od_pair | both airports exist in `ref/airports.json` | referential | quarantine | unknown airport means a wrong route or a typo (line 14: `XYZ`) |
| R-09 | OD pair | od_pair | origin is not the same as destination | business | quarantine | a ticket from an airport back to itself is not a sellable segment (line 23: `BOM-BOM`) |
| R-10 | fare break | fare_amount | a decimal number with at most 2 decimal places | format | quarantine | money is Decimal to 2 dp; a 3rd decimal place means a currency or rounding error upstream (line 33) |
| R-11 | fare break | fare_amount | greater than 0 | business | quarantine | an issue record with a negative or zero fare is a refund or void in the wrong feed (line 26) |
| R-12 | fare break | currency | must exist in `ref/currencies.json` (ISO 4217) | referential | quarantine | we cannot convert or settle an unknown currency (line 41: `INX`) |
| R-13 | ticket | ticket_number | `NNN-NNNNNNNNNN`: 3-digit prefix, hyphen, 10 digits | format | quarantine | a 13-digit ticket number is the settlement key; short numbers cannot match BSP (line 21) |
| R-14 | ticket | ticket_number | the 3-digit prefix equals the airline's `ticket_prefix` (AI = 098) | referential | quarantine | a 125 (BA) ticket in an AI file is plated on the wrong carrier (line 29) |
| R-15 | issue date | issue_date | ISO date `YYYY-MM-DD` | format | quarantine | ambiguous formats like `25/11/2026` break partitioning and comparisons (line 4) |
| R-16 | issue date | issue_date | not after the file's business date | business | quarantine | a ticket cannot be issued in the future; this is a source clock or data error (line 18: 2026-12-25) |
| R-17 | issue date | issue_date | not more than 30 days before the file's business date | late | flag | valid but late: keep it for settlement, but make it visible for the agency debit-memo follow-up (line 20: 56 days) |
| R-18 | agency | agency_iata | exactly 8 digits `^[0-9]{8}$` | format | quarantine | IATA agency codes are 8 digits; without one, commission and ADMs cannot be assigned (line 6: 7 digits) |
| R-19 | ticket | ticket_number | seen earlier in this file | duplicate | skip | an exact resend of an already-accepted ticket; settling it twice would double-count revenue (line 22 = line 2) |
| F-01 | whole file | header | columns exactly `pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata` in this order | schema | quarantine whole file | if a column is renamed we cannot trust any field mapping in the file (`_resend.csv`: `fare_currency`) |

**Expected result for the main file (42 records):** 21 validated, 1 flagged (late), 1 duplicate skipped, 19 quarantined (format 9, referential 5, business 3, required 2). In = out, so the manifest is BALANCED.
**Expected result for the resend file:** the whole file goes to `quarantine/schema/` via F-01.

## Three routing decisions to justify (one or two lines each)

1. **Late ticket** (valid, issued 56 days before the file date): **flag**, not quarantine. The record is correct and has to be settled. Quarantining it would hide real revenue. A `late_issue` flag in `validated/` keeps it in settlement and lets revenue accounting raise an ADM or chase the agency.
2. **Duplicate ticket in the same file**: **skip**. It is an exact copy of a record already in `validated/`, so there's nothing to fix and quarantining it would create noise. The manifest must show `duplicates: 1` with the line number and the line it duplicates (line 22 → line 2), and `rows_in` must still equal the total of everything that went out (BALANCED). That way the skipped record is counted, not lost.
3. **Header renamed** (`currency` → `fare_currency`): **reject the whole file** to `quarantine/schema/`. A header change is a contract break that affects every row, not one bad record. Guessing the mapping could load wrong data silently. The sidecar names F-01 and the missing/unexpected columns, and the airline must resend the file with the agreed header.

## Dates

Date rules compare against the **file's business date** (taken from the file name, `2026-11-25`), **never today's date**.
On a rerun next month, the same file routes exactly the same way. Comparing with today would turn every record "late" after 30 days and change the history. The manifest records the `business_date`, `rules_sha256`, `ref_data_sha256` and `classifier_sha256`, so any rerun can be proved to be identical.
