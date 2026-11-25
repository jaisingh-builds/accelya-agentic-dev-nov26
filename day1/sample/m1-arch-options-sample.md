## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, ~20 MB (about 150,000 rows; up to 50 MB on peak days), UTF-8 with a header row, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** Batch window 00:00-03:00 UTC every day. One file per airline per day (3 airlines today: AI, BA, EK; plan for up to 20), uploaded by agencies to the landing bucket. Several files can land at the same moment. Late or re-sent files may arrive after 03:00, and the same file can be uploaded twice (agency retry, manual re-send, or a corrected file with the same name).

**Must:**
- Count each file exactly once. Finance must never see duplicated counts. Treat a re-upload with identical content (same airline_code + date + content hash/ETag) as a duplicate: log it as `file.duplicate`, quarantine it, and do not count it again. Treat a file with the same name but different content as a correction: keep both versions and flag it for manual review instead of silently overwriting.
- Make row counts per airline_code visible within 5 minutes of upload, with a correlation_id that links the upload, the count and the move.
- Keep the original file unchanged for audit (byte-for-byte copy under `raw/`, never edited in place), and keep processing safe to retry, so a Lambda retry of the same event never double-counts.

**Must not:**
- No servers or containers to patch; no always-on compute between 03:00 and 00:00.
- Never log file contents, fare_amount values, or lists of pnr/ticket_number. Log identifiers and counts only.

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, Lambda memory max 2048 MB, no public buckets, IAM with named actions on ARN-scoped resources only (no `*`).

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop. For each option, also say how it detects and handles duplicate files, and whether a 20 MB file fits in Lambda memory and its 15-minute timeout or has to be streamed.
