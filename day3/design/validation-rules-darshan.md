# M3 Lab 2 - validation rule design (paper first)

**Learner:** `darshan`   **File:** `day3/data/ticket_issue_AI_2026-11-25.csv` (synthetic)

Design every rule on paper **before** you write JSON. One row per rule. Use the five outline areas first,
then add anything else the file needs. Categories: `required` · `format` · `referential` · `business` · `late` · `duplicate`.
Routes: `quarantine` (→ `quarantine/<category>/`) · `flag` (→ `validated/` with a flag) · `skip` (not written, counted).

| Rule id | Area | Field | Check (plain English) | Category | Route | Why (one line) |
|---|---|---|---|---|---|---|
| R-01 | all | pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata | must not be empty | required | quarantine | nothing to settle or trace without them |
| R-02 | PNR | pnr | 6 upper-case letters/digits | format | quarantine | PNR is 6 upper-case alphanumerics |
| R-03 | airline code | airline_code | exactly 2 upper-case letters/digits | format | quarantine | IATA designator is 2 characters (digits allowed, e.g. 6E) |
| R-10 | airline code | airline_code | in `airlines.json` | referential | quarantine | we only settle contracted airlines |
| R-04 | fare class | fare_class | one upper-case letter | format | quarantine | booking class is a single letter |
| R-11 | fare class | fare_class | in `fare_classes.json` | referential | quarantine | only published classes can be priced/refunded |
| R-05 | OD pair | od_pair | `AAA-BBB` (two 3-letter codes, hyphen) | format | quarantine | shape needed before lookups |
| R-12 | OD pair | od_pair | both airports in `airports.json` | referential | quarantine | unknown airports cannot be settled |
| R-15 | OD pair | od_pair | origin ≠ destination | business | quarantine | a journey must go somewhere |
| R-09 | fare break | fare_amount | decimal with at most 2 places | format | quarantine | more places cannot be settled exactly |
| R-16 | fare break | fare_amount | greater than 0 | business | quarantine | issued tickets have a positive fare |
| R-20 | fare break | currency | 3 upper-case letters | format | quarantine | ISO 4217 shape |
| R-13 | fare break | currency | in `currencies.json` | referential | quarantine | only accepted settlement currencies |
| R-06 | ticket | ticket_number | 3 digits, hyphen, 10 digits | format | quarantine | standard ticket number shape |
| R-14 | ticket | ticket_number | 3-digit prefix = the airline's `ticket_prefix` | referential | quarantine | ticket must belong to the issuing airline |
| R-07 | issue date | issue_date | ISO `YYYY-MM-DD` | format | quarantine | other formats are day/month ambiguous |
| R-17 | issue date | issue_date | not after the file's business date | business | quarantine | cannot issue a ticket in the future |
| R-18 | issue date | issue_date | no more than 30 days before the file's business date | late | flag | valid ticket, reported late: settle but make it visible |
| R-08 | agency | agency_iata | exactly 8 digits | format | quarantine | IATA agency code is 8 digits |
| R-19 | ticket | ticket_number | seen earlier in this file | duplicate | skip | keep the first, count the repeat |
| F-01 | whole file | header | columns exactly as agreed | schema | quarantine whole file | a renamed column breaks every rule after it |

## Three routing decisions to justify (one or two lines each)

1. **Late ticket** (valid, issued 56 days before the file date): **flag**. The ticket is well-formed, known and
   genuinely issued, so the money is real and must be settled; quarantining it would hide revenue. The flag puts it in
   `validated/` with `R-18`, so the settlement team can see it and follow up.
2. **Duplicate ticket in the same file**: **skip**. The first occurrence is already in `validated/`; writing the second
   would double-count the ticket in settlement. The manifest must count it (`duplicates: 1`) so that
   rows in = validated + flagged + duplicates + quarantined still balances.
3. **Header renamed** (`currency` → `fare_currency`): **reject the whole file** (`quarantine/schema/`). Every record
   would fail the same way, and field-level rules would give misleading reasons (e.g. "currency required"). The
   producer must fix and resend the file.

## Dates

Date rules compare against the **file's business date** (from the file name, e.g. `2026-11-25`), never today's
date. A rerun next month therefore routes every record exactly as it did the first time: the result depends only on
the file, the rules file and the reference data (all hashed in the manifest).
