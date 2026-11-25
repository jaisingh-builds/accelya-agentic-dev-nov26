## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

Input: CSV file ticket_issue_<airline>_<date>.csv, approximately 25 MB per file, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

Arrival: Each agency uploads one CSV file daily. Assume 100 files per day across all agencies, with peak arrivals of up to 20 files within 5 minutes. Multiple agencies may upload simultaneously.

Must:
Original CSV files must be retained unchanged for audit purposes.
Finance must be able to view successfully processed and rejected row counts per airline.
Duplicate file uploads must be detected and must not result in duplicate ticket counts.

Must not:
No servers to provision, maintain or patch.
Never log or display fare_amount, ticket numbers or PNR lists.

Constraints: serverless only; sandbox limits: max 10 Lambda functions, no public buckets.

Output wanted: two architecture options, answered against the six service-boundary questions for every hop.
