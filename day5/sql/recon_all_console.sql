-- =====================================================================================================
-- BSP remittance reconciliation - ALL statements, for the Athena console (query editor).
--
-- Before you start
--   * Workgroup: accelya-m5-<id>        Database: accelya_m5_<id>   (choose both at the top of the editor)
--   * Replace <BUCKET> below with your bucket name (accelya-m5-<id>-<account>) - 2 places.
--   * Lab 3 must have written s3://<BUCKET>/curated/ticket_issue/, and the remittance CSV must be in
--     s3://<BUCKET>/remittance/  (aws s3 cp day5/data/remittance/bsp_remittance_2026-11-27.csv s3://$B/remittance/)
--   * The console runs ONE statement at a time: select a statement, then Run (Ctrl+Enter).
-- Same SQL as day5/sql/01,02,03,10,11,12. One-command alternative: bash day5/tmp/run_recon_athena.sh <id>
-- =====================================================================================================


-- 1) curated tickets (Parquet, partitioned by settlement_date / airline_code) -------------------------
CREATE EXTERNAL TABLE IF NOT EXISTS ticket_issue (
  pnr            string,
  ticket_number  string,
  airline_name   string,
  fare_class     string,
  origin         string,
  destination    string,
  issue_date     date,
  fare_amount    decimal(12,2),
  currency       string,
  agency_iata    string,
  flags          string,
  business_date  date,
  source_key     string,
  source_line    int
)
PARTITIONED BY (settlement_date date, airline_code string)
STORED AS PARQUET
LOCATION 's3://<BUCKET>/curated/ticket_issue/';


-- 2) register the partition folders (without this, the table reads 0 rows) ------------------------
MSCK REPAIR TABLE ticket_issue;


-- 3) BSP remittance file (CSV with a header row) ------------------------------------------------
CREATE EXTERNAL TABLE IF NOT EXISTS remittance (
  remittance_date  date,
  agency_iata      string,
  airline_code     string,
  ticket_number    string,
  remitted_amount  decimal(12,2),
  currency         string
)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION 's3://<BUCKET>/remittance/'
TBLPROPERTIES ('skip.header.line.count'='1');


-- 4) sanity check: expect 606 tickets, 356 remittance lines, cut-off 2026-11-27 ---------------------
SELECT (SELECT count(*) FROM ticket_issue)          AS tickets,
       (SELECT count(*) FROM remittance)            AS remittance_lines,
       (SELECT max(remittance_date) FROM remittance) AS cutoff;


-- 5) unmatched remittance lines: unknown ticket or wrong amount (expect 5 rows) ------------------
SELECT
  r.ticket_number,
  r.agency_iata,
  r.remitted_amount,
  t.fare_amount,
  CASE WHEN t.ticket_number IS NULL THEN 'UNKNOWN_TICKET' ELSE 'AMOUNT_MISMATCH' END AS reason
FROM remittance r
LEFT JOIN ticket_issue t ON t.ticket_number = r.ticket_number
WHERE t.ticket_number IS NULL
   OR r.remitted_amount <> t.fare_amount
ORDER BY r.ticket_number;


-- 6) the reconciliation view: one row per ticket on either side (expect 608 rows) -----------------
CREATE OR REPLACE VIEW settlement_recon AS
WITH cutoff AS (
  SELECT max(remittance_date) AS cutoff_date FROM remittance
)
SELECT
  coalesce(t.ticket_number, r.ticket_number) AS ticket_number,
  coalesce(t.airline_code, r.airline_code)   AS airline_code,
  coalesce(t.agency_iata, r.agency_iata)     AS agency_iata,
  t.settlement_date,
  t.fare_amount,
  r.remitted_amount,
  CASE
    WHEN r.ticket_number IS NOT NULL AND t.ticket_number IS NULL THEN 'UNKNOWN_TICKET'
    WHEN r.ticket_number IS NOT NULL AND r.remitted_amount <> t.fare_amount THEN 'AMOUNT_MISMATCH'
    WHEN r.ticket_number IS NOT NULL THEN 'MATCHED'
    WHEN t.settlement_date > c.cutoff_date THEN 'NOT_DUE'
    ELSE 'MISSING_REMITTANCE'
  END AS status
FROM ticket_issue t
FULL OUTER JOIN remittance r ON t.ticket_number = r.ticket_number
CROSS JOIN cutoff c;


-- 7) settlement summary finance signs off (expect MATCHED 351, NOT_DUE 247, MISSING_REMITTANCE 5,
--    AMOUNT_MISMATCH 3, UNKNOWN_TICKET 2) ---------------------------------------------------------
SELECT status,
       count(*)             AS tickets,
       sum(fare_amount)     AS fare_total,
       sum(remitted_amount) AS remitted_total
FROM settlement_recon
GROUP BY status
ORDER BY status;


-- 8) the tickets that were due and not paid -----------------------------------------------------
SELECT ticket_number, airline_code, agency_iata, settlement_date, fare_amount
FROM settlement_recon
WHERE status = 'MISSING_REMITTANCE'
ORDER BY ticket_number;


-- 9) per airline, per status (for the airline-level settlement report) ---------------------------
SELECT airline_code, status, count(*) AS tickets,
       sum(fare_amount) AS fare_total, sum(remitted_amount) AS remitted_total,
       sum(coalesce(remitted_amount, 0)) - sum(CASE WHEN status <> 'NOT_DUE' THEN coalesce(fare_amount, 0) ELSE 0 END) AS net_difference
FROM settlement_recon
GROUP BY airline_code, status
ORDER BY airline_code, status;
