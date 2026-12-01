#!/usr/bin/env bash
# BSP remittance reconciliation in Athena, end to end, one command.
#
# Usage (Git Bash, repo root, AFTER Lab 3 has written curated/ in this sandbox):
#     bash <(tr -d '\r' < day5/tmp/run_recon_athena.sh) <learner-id> [remittance.csv]
#   e.g. bash <(tr -d '\r' < day5/tmp/run_recon_athena.sh) gg5
#
# Steps
#   1 upload the remittance file to s3://$B/remittance/
#   2 register the tables (explicit DDL, no crawler) and load the 7 partitions
#   3 unmatched remittance lines           (day5/sql/10_unmatched_remittance.sql)
#   4 (re)create the settlement_recon view (day5/sql/11_settlement_recon.sql)
#   5 settlement summary, one line per status (day5/sql/12_recon_summary.sql)
#   6 check both against the answer key   (day5/scripts/check_recon.py)
# Everything runs in workgroup $WG (100 MB scan cap) against database $GDB. Re-runnable: DDL is IF NOT EXISTS / OR REPLACE.
set -uo pipefail
export AWS_PROFILE=${AWS_PROFILE:-accelya} MSYS_NO_PATHCONV=1 PYTHONUTF8=1
ID=${1:?usage: run_recon_athena.sh <learner-id> [remittance.csv]}
REMIT=${2:-day5/data/remittance/bsp_remittance_2026-11-27.csv}
cd "$(git rev-parse --show-toplevel)" || exit 2
set +u; source day5/scripts/env.sh "$ID" >/dev/null; set -u
PY=python; [ -x .venv/Scripts/python.exe ] && PY=.venv/Scripts/python.exe
athena() { $PY day5/scripts/athena.py "$@"; }
step() { echo; echo "== $*"; }
die() { echo "STOPPED: $*"; exit 1; }

echo "Remittance reconciliation  learner=$L  workgroup=$WG  database=$GDB"
aws sts get-caller-identity --query Arn --output text >/dev/null 2>&1 || die "AWS credentials: aws configure --profile $AWS_PROFILE"
[ -f "$REMIT" ] || die "no remittance file at $REMIT"
n=$(aws s3 ls "s3://$B/curated/ticket_issue/" --recursive 2>/dev/null | grep -c '\.parquet$')
[ "$n" -gt 0 ] || die "no curated Parquet in s3://\$B/curated/ - run Lab 3 (the enrich task) first"

step "1 upload remittance file ($REMIT)"
aws s3 cp "$REMIT" "s3://$B/remittance/" --only-show-errors || die "upload failed"
echo "uploaded $(basename "$REMIT")"

step "2 tables + partitions"
athena day5/sql/01_create_curated.sql     | tail -1 || die "01_create_curated"
athena day5/sql/02_load_partitions.sql    | tail -1 || die "02_load_partitions"
athena day5/sql/03_create_remittance.sql  | tail -1 || die "03_create_remittance"
athena -e "SELECT (SELECT count(*) FROM ticket_issue) AS tickets, (SELECT count(*) FROM remittance) AS remittance_lines, (SELECT max(remittance_date) FROM remittance) AS cutoff"

step "3 unmatched remittance lines"
athena day5/sql/10_unmatched_remittance.sql || die "10_unmatched_remittance"

step "4 settlement_recon view"
athena day5/sql/11_settlement_recon.sql | tail -1 || die "11_settlement_recon"

step "5 settlement summary (what finance signs off)"
athena day5/sql/12_recon_summary.sql || die "12_recon_summary"
athena -e "SELECT ticket_number, airline_code, settlement_date, fare_amount FROM settlement_recon WHERE status = 'MISSING_REMITTANCE' ORDER BY ticket_number"

step "6 check against the answer key"
$PY day5/scripts/check_recon.py
