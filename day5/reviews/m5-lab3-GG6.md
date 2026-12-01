# M5 Lab 3 - run the enrich task once

**Learner:** gg5 (branch `day5-GG6`)  **Date:** 2026-11-30  **Region:** us-east-1 (standard sandbox)
**Stack:** `accelya-m5-gg5`  **Image:** `accelya-m5-gg5-enrich:v1` (built in CodeBuild, 104 MB)
**Run:** correlation_id `gg5-d5-001`, ECS Fargate task `2595a263eb2343f2b4e7089a992c8993`

Re-run end to end in a fresh sandbox (deploy -> build -> sync input -> run once -> verify). Results are identical to the
first run of the day (10:03): same input, same code, same output.

## Results

| # | Check | Expected | Result |
|---|---|---|---|
| 1 | Input files in `validated/` | 21 | **21** |
| 2 | Task status / exit code | STOPPED, exit 0 | **STOPPED, exit 0** - "Essential container in task exited", 29 s running (12:41:41 -> 12:42:10 IST) |
| 3 | Task logs vs logging contract (`check_logs.py`) | CONFORMANT | **CONFORMANT** |
| 4 | Log lines carrying `gg5-d5-001` | 30 | **30 of 30** |
| 5 | Log events | - | 1 `job.started` · 21 `file.read` · 7 `partition.written` · 1 `job.finished` |
| 6 | Parquet partitions under `curated/ticket_issue/` | 7 | **7** |
| 7 | Manifest `manifests/curated/ticket_issue.manifest.json` | `606 606 balanced True` | **`606 606 balanced True 7 partitions`** |
| 8 | Money type in Parquet | `decimal(12,2)` | **`fare_amount: decimal128(12, 2)`** - no float |

**Partitions** (`settlement_date` / `airline_code`):
`2026-10-09/AI` · `2026-11-27/AI` · `2026-11-27/BA` · `2026-11-27/EK` · `2026-12-04/AI` · `2026-12-04/BA` · `2026-12-04/EK`
The single 2026-10-09 partition holds the late ticket flagged by rule R-19 on Day 3 (an older settlement cycle).

**Manifest totals by airline:** AI 293 · BA 130 · EK 183 = 606. `correlation_id` in the manifest: `gg5-d5-001`.

## Commands used (Git Bash, repo root)

```bash
export AWS_PROFILE=accelya MSYS_NO_PATHCONV=1 PYTHONUTF8=1
source day5/scripts/env.sh gg5
aws s3 sync day5/data/validated s3://$B/validated/ --quiet
aws s3 ls s3://$B/validated/ --recursive | wc -l
TASK=$(aws ecs run-task --cluster $CL --task-definition $TD --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET],securityGroups=[$SG],assignPublicIp=ENABLED}" \
  --overrides '{"containerOverrides":[{"name":"enrich","environment":[{"name":"CORRELATION_ID","value":"'$L'-d5-001"}]}]}' \
  --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $CL --tasks $TASK
aws ecs describe-tasks --cluster $CL --tasks $TASK --query 'tasks[0].{status:lastStatus,exit:containers[0].exitCode,reason:stoppedReason}'
python day5/scripts/task_logs.py $TASK | python day2/scripts/check_logs.py -
python day5/scripts/task_logs.py $TASK | grep -c "$L-d5-001"
aws s3 ls s3://$B/curated/ticket_issue/ --recursive | awk '{print $4}'
aws s3 cp s3://$B/manifests/curated/ticket_issue.manifest.json - \
  | python -c "import json,sys; m=json.load(sys.stdin); print(m['rows_in'], m['rows_out'], 'balanced', m['balanced'], len(m['partitions']), 'partitions')"
```

## Why Fargate for this job
- **Run to completion:** one task, once a night, stops when done - billed per second (29 s here), nothing idle.
- **Dependency:** pyarrow is ~100 MB of native code - an image, not a Lambda zip.
- **Growth:** 1-10 min today fits Lambda, but leaves no room under the 15-minute limit; a task has no time limit.
- **Flip:** if runs stay reliably under ~5 min, a Lambda container image would be simpler (no VPC, no cluster).

## Notes
- Lab 2 Dockerfile: `check_dockerfile.py` 8/8 (pinned `python:3.12.12-slim` from ECR Public, requirements before code,
  `--no-cache-dir`, only `enrich.py` + `ref/`, non-root user, exec-form ENTRYPOINT).
- ECR tags are immutable: a second push of `v1` into the same repository is rejected (seen in an earlier sandbox);
  a code change ships as `v2` with `ImageTag=v2`.
- Stopped-task details expire from ECS after about an hour; the log stream (14 days), Parquet and manifest remain as evidence.
- No account id, task ARN or account-qualified bucket name is recorded here.
