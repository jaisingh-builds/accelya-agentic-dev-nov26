## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, ~1-2 KB (12-25 ticket rows plus one header row in today's samples), columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** One file per airline per day, uploaded by agencies to the `raw/` zone of the S3 bucket at any time of day; today that is 3 files a day (AI, BA, EK), and the design should cope with more airlines without changes.

**Must:**
- Keep every uploaded file unchanged in `raw/` for audit (no overwrite, no edit in place).
- Make the ticket count per airline (`airline_code`, `row_count`) visible to finance within 5 minutes of upload.
- Trace every file end to end with one `correlation_id` on every log line (one JSON object per line).

**Must not:**
- No servers or containers to patch or keep running (no EC2, no ECS).
- Never log `fare_amount`, PNRs, ticket numbers or file contents - log only identifiers and counts.

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop.
