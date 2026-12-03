## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_QF_<date>.csv` (airline_code QF), ~10 MB per file, about 10 ticket rows per file plus a header. Columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** 2 files per day, uploaded to S3 under `raw/`.

**Must:**
- Row count (tickets) per airline_code visible to finance within 5 minutes of upload.
- Every uploaded file kept unchanged in `raw/` for audit.

**Must not:**
- Never log fare_amount.
- No servers to patch.

**Constraints:** serverless only.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.
