## ROLE
You are a senior business analyst writing a Business Requirements Document (BRD) for Accelya's airline
settlement platform. An AWS data engineering team will design and build from it, and it is reviewed
before anyone writes code.

## CONTEXT
- One-line business requirement (from the business):
  **Every ticket-issue file an agency sends must be validated record by record before settlement, so
  finance only settles clean tickets and can see, per file, what was rejected and why.**
- Files: `ticket_issue_<airline>_<YYYY-MM-DD>.csv`, one per airline per business day, columns: pnr,
  ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.
  Volume: about 40 files a day, up to ~100,000 records each, most arriving 00:00-03:00 IST; validation results for a file are needed before the 06:00 IST settlement run.
- Storage zones already agreed: raw (the file exactly as received, never changed), validated, quarantine
  (by reason), curated (for reporting, later).
- Validation rule design from our team (summarise, don't paste JSON):
  - Header must match the agreed 9 columns exactly, in order; a renamed column (e.g. currency -> fare_currency) -> whole file to quarantine/schema.
  - ticket_number must be 3-digit prefix + 10 digits, and the prefix must belong to the file's airline -> quarantine/format or quarantine/referential.
  - airline_code, fare_class, both od_pair airports and currency must exist in the reference lists; od_pair origin must differ from destination -> quarantine/referential or quarantine/business.
  - fare_amount must be above 0 with at most 2 decimal places; issue_date must be ISO and not after the file's business date -> quarantine/format or quarantine/business.
  - issue_date more than 30 days before the file's business date -> validated with a late flag (not quarantined); a ticket_number repeated in the same file -> skipped and counted as a duplicate.
- Standards every requirement must respect: docs/LOGGING_CONTRACT.md (one JSON object per log record,
  correlation_id on every record, identifiers and counts only - never record contents or fares).
- Platform principles already agreed for the settlement platform (docs/REFERENCE_ARCHITECTURE.md):
  - Determinism: the same file with the same rule and reference-data versions always gives the same routing, on every rerun; date rules compare with the file's business date, never today.
  - Audit: every received file is kept unchanged; each run records the versions (hashes) of the rules, reference data and validator it used.
  - Rule changes need a reviewer who is not the author, plus a before/after routing comparison on recent files, before they go live.
  - Failures are alarmed to a human; nothing is deleted silently. Quarantine is kept 30 days; logs 30 days in production.
- Synthetic data only. Use airline vocabulary: pnr, ticket_number, fare_class, od_pair, settlement.

## EXAMPLES
A good functional requirement looks like this:
> **FR-3 Record routing.** Each record goes to exactly one outcome: validated, flagged (validated with a
> flag), quarantine/<reason>, or skipped as a duplicate.
> *Acceptance:* for the synthetic file ticket_issue_AI_2026-11-25.csv, records in = validated + flagged +
> quarantined + skipped (42 = 42), and every quarantined record names its rule id.

## NON-GOALS
- Do not choose AWS services, write code or draw an architecture. That is the design step, tomorrow.
- Do not estimate effort or cost in money.
- Do not invent requirements the business didn't give: list them as open questions instead.
- Do not specify how quarantined records are corrected and resubmitted by the agency (the repair workflow is a later phase); only that they are visible and traceable.

## OUTPUT FORMAT
Markdown, at most 900 words, with exactly these `##` sections:
1. Problem statement (who feels the pain today)
2. Scope (in scope / out of scope, as two short lists)
3. Functional requirements (FR-1, FR-2, ... each with a one-line *Acceptance:* criterion that can be tested)
4. Non-functional requirements (one line each for: correctness, security, observability, scalability, cost)
5. Data handling (what is kept in each zone, for how long, and who may read quarantine)
6. Open questions for the business (numbered)

## REVISION
(Draft 1: leave this section empty. Draft 2: paste your review's revision notes here, then run again.)
