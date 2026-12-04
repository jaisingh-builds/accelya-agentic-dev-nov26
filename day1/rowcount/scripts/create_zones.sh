#!/usr/bin/env bash
# Create the four landing-zone markers in the rowcount bucket (idempotent).
# Run AFTER the rowcount stack is deployed, from the repo root:
#     source day1/scripts/env.sh <your-id>
#     bash day1/rowcount/scripts/create_zones.sh
#
# Markers are zero-byte objects named "<zone>/". They don't end in .csv, so the
# row-count trigger ignores them.
set -euo pipefail

: "${L:?run 'source day1/scripts/env.sh <your-id>' first}"
REGION="${AWS_DEFAULT_REGION:-us-east-1}"
ACCT=$(aws sts get-caller-identity --query Account --output text)
BUCKET="accelya-m1-${L}-rowcount-${ACCT}"
ZONES=(raw/ validated/ curated/ quarantine/)

if ! aws s3api head-bucket --bucket "$BUCKET" --region "$REGION" 2>/dev/null; then
  echo "{\"level\":\"ERROR\",\"service\":\"create-zones\",\"message\":\"bucket.missing\",\"bucket\":\"$BUCKET\"}" >&2
  echo "Deploy the rowcount stack first." >&2
  exit 1
fi

for zone in "${ZONES[@]}"; do
  aws s3api put-object --bucket "$BUCKET" --key "$zone" --region "$REGION" \
    --server-side-encryption AES256 >/dev/null
  echo "{\"level\":\"INFO\",\"service\":\"create-zones\",\"message\":\"zone.ready\",\"bucket\":\"$BUCKET\",\"zone\":\"$zone\"}"
done

echo
aws s3 ls "s3://$BUCKET/" --region "$REGION"
