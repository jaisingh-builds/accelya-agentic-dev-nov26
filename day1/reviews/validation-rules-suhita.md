# M3 Lab 2 - validation rule design (paper first)

**Learner:** `suhita`   **File:** `day3/data/ticket_issue_AI_2026-11-25.csv` (synthetic, 42 rows)
**Business date of the file:** `2026-11-25` (taken from the file name)
**Reference data:** `day3/data/ref/airlines.json`, `fare_classes.json`, `currencies.json`, `airports.json`

Categories: `required` · `format` · `referential` · `business` · `late` · `duplicate`.
Routes: `quarantine` (→ `quarantine/<category>/`) · `flag` (→ `validated/` with a flag) · `skip` (not written, counted).
Rules run in phase order required → format → referential → business → late → duplicate; the first failing quarantine rule decides the category.

| Rule id | Area | Field | Check (plain English) | Category | Route | Why (one line) |
|---|---|---|---|---|---|---|
| R-01 | all | pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata | must not be empty | required | quarantine | Every column is needed to settle, price or trace the ticket |
| R-02 | PNR | pnr | exactly 6 upper-case letters/digits (`^[A-Z0-9]{6}$`) | format | quarantine | PNR is a 6-character upper-case record locator |
| R-03 | airline code | airline_code | exactly 2 upper-case letters/digits (`^[A-Z0-9]{2}$`, e.g. `AI`, `6E`) | format | quarantine | IATA airline designators are 2 characters; digits are allowed |
| R-04 | airline code | airline_code | is in `airlines.json` | referential | quarantine | We only settle airlines we have a contract and ticket prefix for |
| R-05 | fare class | fare_class | exactly 1 upper-case letter (`^[A-Z]$`) | format | quarantine | Booking class is one letter; lower case means a broken feed |
| R-06 | fare class | fare_class | is in `fare_classes.json` | referential | quarantine | Only published classes can be priced and refunded |
| R-07 | OD pair | od_pair | `AAA-BBB`: two 3-letter codes joined by a hyphen (`^[A-Z]{3}-[A-Z]{3}$`) | format | quarantine | Origin and destination must be separable |
| R-08 | OD pair | od_pair | both airports are in `airports.json` | referential | quarantine | An unknown airport can't be routed or taxed |
| R-09 | OD pair | od_pair | origin is different from destination | business | quarantine | A journey from an airport to itself is not a real sale |
| R-10 | fare break | fare_amount | a number with at most 2 decimal places | format | quarantine | Money has 2 decimals; a 3rd decimal means a bad conversion |
| R-11 | fare break | fare_amount | greater than 0 | business | quarantine | An issued ticket can't have a zero or negative fare (refunds come through a different flow) |
| R-12 | fare break | currency | is in `currencies.json` (ISO 4217 accepted list) | referential | quarantine | We can only settle in currencies we accept |
| R-13 | ticket | ticket_number | 3-digit prefix, hyphen, 10 digits (`^\d{3}-\d{10}$`) | format | quarantine | IATA ticket numbers are 13 digits: 3-digit airline code + 10-digit serial |
| R-14 | ticket | ticket_number | 3-digit prefix equals the `ticket_prefix` of the row's `airline_code` in `airlines.json` | referential | quarantine | A ticket on another airline's stock would be settled to the wrong carrier |
| R-15 | issue date | issue_date | ISO date `YYYY-MM-DD` | format | quarantine | One unambiguous date format (25/11/2026 vs 11/25/2026) |
| R-16 | issue date | issue_date | on or before the file's business date | business | quarantine | A ticket can't be issued after the file that reports it |
| R-17 | issue date | issue_date | no more than 30 days before the file's business date | late | flag | Valid but late: settle it, but make it visible for follow-up |
| R-18 | agency | agency_iata | exactly 8 digits (`^\d{8}$`) | format | quarantine | IATA agency numeric codes are 8 digits; anything else can't be billed |
| R-19 | ticket | ticket_number | seen earlier in this file (in an accepted record) | duplicate | skip | Keep the first copy, skip and count the repeat so nothing is settled twice |
| F-01 | whole file | header | columns exactly `pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata` | schema | quarantine whole file | A renamed or missing column breaks every rule after it |

## Walk-through against the file (expected outcome)

| Line | Value that fails | First failing rule | Route |
|---|---|---|---|
| 3 | airline_code `AIR` | R-03 format | quarantine/format |
| 4 | issue_date `25/11/2026` | R-15 format | quarantine/format |
| 6 | agency_iata `1234567` (7 digits) | R-18 format | quarantine/format |
| 8 | ticket_number empty | R-01 required | quarantine/required |
| 10 | pnr `AB12C` (5 chars) | R-02 format | quarantine/format |
| 14 | od_pair `BOM-XYZ` | R-08 referential | quarantine/referential |
| 15 | airline_code `XX` | R-04 referential | quarantine/referential |
| 16 | fare_class `R` | R-06 referential | quarantine/referential |
| 18 | issue_date `2026-12-25` (after file date) | R-16 business | quarantine/business |
| 20 | issue_date `2026-09-30` (56 days before) | R-17 late | **flag** → validated/ |
| 21 | ticket_number `098-75716779` (8 digits) | R-13 format | quarantine/format |
| 22 | repeat of line 2 (`098-2015079145`) | R-19 duplicate | **skip** (counted) |
| 23 | od_pair `BOM-BOM` | R-09 business | quarantine/business |
| 24 | pnr empty | R-01 required | quarantine/required |
| 26 | fare_amount `-1200.00` | R-11 business | quarantine/business |
| 28 | fare_class `k` | R-05 format | quarantine/format |
| 29 | ticket `125-…` on airline `AI` (prefix 098) | R-14 referential | quarantine/referential |
| 31 | pnr `ab12cd` | R-02 format | quarantine/format |
| 32 | od_pair `BOMDXB` | R-07 format | quarantine/format |
| 33 | fare_amount `4520.555` | R-10 format | quarantine/format |
| 41 | currency `INX` | R-12 referential | quarantine/referential |

**Tally:** 42 rows = **21 clean + 1 flagged + 19 quarantined + 1 duplicate skipped**

| Quarantine category | Count | Lines |
|---|---|---|
| format | 9 | 3, 4, 6, 10, 21, 28, 31, 32, 33 |
| required | 2 | 8, 24 |
| referential | 5 | 14, 15, 16, 29, 41 |
| business | 3 | 18, 23, 26 |
| **Total quarantined** | **19** | |

> Check with `classify.py --check` in Lab 3; the expected total is 42/42.

## Three routing decisions to justify

1. **Late ticket** (valid, issued 56 days before the file date): **flag**, not quarantine. Every field is valid and the ticket was really sold, so holding it back would delay real revenue; flagging lands it in `validated/` for settlement while making the late reporting visible for follow-up with the agency.
2. **Duplicate ticket in the same file**: **skip**. The first copy is already accepted, so writing the repeat would settle the same ticket twice; quarantining it would make someone review a row that needs no fix. The manifest must show the skipped count (`duplicates_skipped: 1`) with the line number and `ticket_number`, so 42 in = 22 validated + 19 quarantined + 1 skipped reconciles.
3. **Header renamed** (`currency` → `fare_currency`): **reject the whole file** (F-01). Without the agreed column the currency rule can't run on any row and a wrong mapping would misprice every ticket; one bad header is a file-level contract break, so the agency must resend a corrected file.

## Dates

All date rules compare against the **file's business date** (`2026-11-25`, from the file name), never today's date.
A rerun next month gives exactly the same result. If we used today's date, every ticket would become "late" (or worse) on a rerun, and the same file would be classified differently each time it is processed.
