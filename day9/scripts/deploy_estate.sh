#!/usr/bin/env bash
# Day 9 Lab 0: deploy the whole estate Modules 4-8 built, from the reviewed solutions, in about 10 minutes.
#   bash day9/scripts/deploy_estate.sh <your-id>
# 1. copies day9/given/ into day4, day5 and day8 (the reviewed Day 4 processor, the Day 5 Dockerfile, the Day 8 decider)
# 2. in parallel, each with its own log in day9/runs/:
#      batch      accelya-m4-<id>  sam build + deploy
#      container  accelya-m5-<id>  sam deploy, image v1 built in CodeBuild (no local Docker), input landed in validated/
#      events     accelya-m8-<id>  deploy, publish the model artefact, deploy again with ModelVersion=refund-risk-v1
# 3. prints one line per stack. Re-running is safe: an existing stack is updated or left as it is.
set -uo pipefail
L=${1:?usage: deploy_estate.sh <learner-id>}
cd "$(dirname "$0")/../.."
P0="${AWS_PROFILE:-}"
set +u; . day1/scripts/env.sh "$L" >/dev/null || exit 1; set -u
# env.sh forces the profile 'accelya'; keep the one the caller chose (e.g. AWS_PROFILE=accelya-d7) and re-read the account
if [ -n "$P0" ]; then export AWS_PROFILE="$P0"; ACCT=$(aws sts get-caller-identity --query Account --output text) || exit 1; fi
mkdir -p day9/runs
cp day9/given/day4/service.py day9/given/day4/handler.py day4/src/processor/
cp day9/given/day4/validation_rules.json day4/src/processor/rules/
cp day9/given/day4/template.yaml day4/template.yaml
cp day9/given/day5/Dockerfile day5/job/Dockerfile
# (day8 decider is NOT overwritten here: this learner's own risk.py, emf.py and handler.py are kept)
CV=$(git rev-parse --short HEAD)
GDB="accelya_m5_$(echo "$L" | tr '-' '_')"
deployed() { aws cloudformation describe-stacks --stack-name "$1" --query 'Stacks[0].StackStatus' --output text 2>/dev/null; }
ok() { case "$(deployed "$1")" in CREATE_COMPLETE|UPDATE_COMPLETE) return 0;; *) return 1;; esac; }

( cd day4 && sam build >/dev/null && sam deploy --stack-name "accelya-m4-$L" $F --parameter-overrides LearnerId="$L" --no-fail-on-empty-changeset
) > day9/runs/estate-batch.log 2>&1 &
P4=$!
( cd day5 && sam deploy --template-file template.yaml --stack-name "accelya-m5-$L" $F --parameter-overrides LearnerId="$L" GlueDatabase="$GDB" --no-fail-on-empty-changeset \
  && cd .. && python3 day5/scripts/build_in_cloud.py "$L" \
  && aws s3 sync day5/data/validated "s3://accelya-m5-$L-$ACCT/validated/" --quiet && echo "validated/ landed"
) > day9/runs/estate-container.log 2>&1 &
P5=$!
( cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml >/dev/null \
  && sam deploy --stack-name "accelya-m8-$L" $F --parameter-overrides LearnerId="$L" CodeVersion="$CV" ModelVersion=none ModelTimeoutMs=2000 AcceptedSchemaVersions=1.0,1.1 --no-fail-on-empty-changeset
  # no model endpoint: this sandbox user cannot sagemaker:CreateModel, so ModelVersion stays none (decider falls back to R-NOMODEL)
) > day9/runs/estate-events.log 2>&1 &
P8=$!
echo "deploying batch, container and events+model in parallel (about 10 minutes): logs in day9/runs/estate-*.log"
wait $P4; wait $P5; R5=$?; wait $P8
for s in m4 m5 m8; do
  st=$(deployed "accelya-$s-$L"); printf '  %-22s %s\n' "accelya-$s-$L" "${st:-NOT DEPLOYED}"
done
grep -h "build SUCCEEDED\|pushed" day9/runs/estate-container.log | tail -1
[ $R5 -eq 0 ] || echo "  container: see day9/runs/estate-container.log"
ok "accelya-m4-$L" && ok "accelya-m5-$L" && ok "accelya-m8-$L" && echo "ESTATE READY" || { echo "ESTATE NOT READY: read the log of the stack above"; exit 1; }
