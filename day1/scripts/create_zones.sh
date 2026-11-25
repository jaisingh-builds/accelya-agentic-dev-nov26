#!/usr/bin/env bash
# Create the S3 landing zones in your Lab bucket. Run AFTER sam deploy.
# Usage: bash day1/scripts/create_zones.sh <learner-id>
#
# Zones (S3 has no real folders - each zone is a zero-byte "<zone>/" marker so it shows in the console):
#   raw/         files exactly as uploaded; triggers the ingest + row-counter Lambdas
#   validated/   files that passed checks; the reader role may list this zone
#   curated/     cleaned, analysis-ready data
#   quarantine/  files that failed validation, held for manual review
#
# Safe to re-run: putting an existing marker again changes nothing that matters.
# Note: the raw/ marker fires the ingest Lambda once (it logs record_count 0). This is expected.
set -euo pipefail
L=${1:?usage: create_zones.sh <learner-id>}
export AWS_DEFAULT_REGION=${AWS_DEFAULT_REGION:-us-east-1}
[ -n "${AWS_PROFILE:-}" ] || { aws configure list-profiles 2>/dev/null | grep -qx accelya && export AWS_PROFILE=accelya; }
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="accelya-m1-${L}-${ACCT}"
ZONES="raw validated curated quarantine"

if ! aws s3api head-bucket --bucket "$BUCKET" >/dev/null 2>&1; then
  echo "Bucket s3://${BUCKET} not found (or no access). Deploy the Lab stack first:"
  echo "  cd day1 && sam build && sam deploy --stack-name accelya-m1-${L} \$F --parameter-overrides LearnerId=${L}"
  exit 1
fi

echo "Creating landing zones in s3://${BUCKET} (profile=${AWS_PROFILE:-default} region=${AWS_DEFAULT_REGION})"
for Z in $ZONES; do
  aws s3api put-object --bucket "$BUCKET" --key "${Z}/" --content-length 0 >/dev/null
  echo "  created ${Z}/"
done

echo "Zones now in the bucket:"
aws s3 ls "s3://${BUCKET}/"
