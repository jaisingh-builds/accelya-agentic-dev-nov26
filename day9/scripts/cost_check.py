#!/usr/bin/env python3
"""Lab 4: the cost checklist for YOUR estate. Read-only: it reports settings; YOU decide in
day9/reviews/m9-cost-review.md which are fine and which to change. Prices are not printed on purpose
(they differ by region and change): look them up on the AWS pricing pages when you judge a line.

    python3 day9/scripts/cost_check.py          # after source day9/scripts/env.sh <your-id>

Each line: CHECK (a setting to look at), WATCH (a likely cost leak), or OK (already decided).
"""
import os
import sys
from datetime import datetime, timedelta, timezone

import boto3


def say(level, area, text):
    print(f"  {level:<5}  {area:<10}  {text}")
    return level == "WATCH"


def main():
    L = os.environ.get("L")
    acct = os.environ.get("ACCT")
    if not L or not acct:
        print("L/ACCT not set: source day9/scripts/env.sh <your-id>", file=sys.stderr); return 2
    logs, lam, sqs, cw = (boto3.client(s) for s in ("logs", "lambda", "sqs", "cloudwatch"))
    ecr, athena, sm, s3 = (boto3.client(s) for s in ("ecr", "athena", "sagemaker", "s3"))
    watch = 0

    print("Logs: ingestion and storage are billed per GB; retention is the storage decision")
    for prefix in (f"/aws/lambda/accelya-m4-{L}-", f"/ecs/accelya-m5-{L}-", f"/aws/codebuild/accelya-m5-{L}-",
                   f"/aws/lambda/accelya-m8-{L}-", f"/aws/sagemaker/Endpoints/accelya-m8-{L}-"):
        for g in logs.describe_log_groups(logGroupNamePrefix=prefix).get("logGroups", []):
            kept = f"{g['retentionInDays']} days" if "retentionInDays" in g else "NEVER EXPIRES"
            watch += say("WATCH" if "retentionInDays" not in g else "OK", "logs",
                         f"{g['logGroupName']}  retention {kept}, stored {g.get('storedBytes', 0) / 1024:.0f} KB")

    print("Lambda: billed per request and per GB-second (memory x duration)")
    for fn in (f"accelya-m4-{L}-processor", f"accelya-m8-{L}-refund-decider"):
        try:
            c = lam.get_function_configuration(FunctionName=fn)
        except lam.exceptions.ResourceNotFoundException:
            continue
        say("CHECK", "lambda", f"{fn}  {c['MemorySize']} MB, timeout {c['Timeout']} s, {c.get('Architectures', ['x86_64'])[0]}"
            " - is the memory sized from the REPORT lines (insights.py lambda_health)?")

    print("SQS: billed per request - an event source mapping polls even when the queue is empty")
    end = datetime.now(timezone.utc)
    for q in (f"accelya-m8-{L}-refund-events.fifo",):
        pts = cw.get_metric_statistics(Namespace="AWS/SQS", MetricName="NumberOfEmptyReceives",
                                       Dimensions=[{"Name": "QueueName", "Value": q}], StartTime=end - timedelta(hours=24),
                                       EndTime=end, Period=86400, Statistics=["Sum"])["Datapoints"]
        n = int(sum(p["Sum"] for p in pts))
        say("CHECK", "sqs", f"{q}  {n} empty receives in 24 h (the Lambda poller's long-polling; free-tier sized?)")

    print("Containers: ECR storage per GB-month; Fargate per vCPU and GB per second while a task runs")
    try:
        imgs = ecr.describe_images(repositoryName=f"accelya-m5-{L}-enrich")["imageDetails"]
        mb = sum(i.get("imageSizeInBytes", 0) for i in imgs) / 1e6
        try:
            ecr.get_lifecycle_policy(repositoryName=f"accelya-m5-{L}-enrich")
            lc = "lifecycle policy set"
        except ecr.exceptions.LifecyclePolicyNotFoundException:
            lc = "NO lifecycle policy"
        watch += say("OK" if lc.startswith("life") else "WATCH", "ecr", f"{len(imgs)} image(s), {mb:.0f} MB, {lc}")
    except Exception:
        pass
    try:
        td = boto3.client("ecs").describe_task_definition(taskDefinition=f"accelya-m5-{L}-enrich")["taskDefinition"]
        say("CHECK", "fargate", f"{td['family']}:{td['revision']}  cpu {td['cpu']}, memory {td['memory']} MB - "
            "sized from the job's own manifest?")
    except Exception:
        pass

    print("Athena: billed per TB scanned")
    try:
        wg = athena.get_work_group(WorkGroup=f"accelya-m5-{L}")["WorkGroup"]["Configuration"]
        cut = wg.get("BytesScannedCutoffPerQuery")
        watch += say("OK" if cut else "WATCH", "athena",
                     f"workgroup accelya-m5-{L}: " + (f"cut-off {cut / 1e6:.0f} MB per query" if cut else "NO scan cut-off"))
    except Exception:
        pass

    print("Model: a serverless endpoint is billed per request and per GB-second of inference; idle costs nothing")
    try:
        ep = sm.describe_endpoint(EndpointName=f"accelya-m8-{L}-refund-risk")
        cfg = sm.describe_endpoint_config(EndpointConfigName=ep["EndpointConfigName"])["ProductionVariants"][0]
        sc = cfg.get("ServerlessConfig")
        if sc:
            say("CHECK", "sagemaker", f"serverless, {sc['MemorySizeInMB']} MB, max concurrency {sc['MaxConcurrency']}"
                " - memory sets the price per second AND the cold start")
        else:
            watch += say("WATCH", "sagemaker", f"instance {cfg.get('InstanceType')} x{cfg.get('InitialInstanceCount')}: billed every hour, used or not")
    except Exception:
        say("OK", "sagemaker", "no endpoint")

    print("S3: storage per GB-month; lifecycle rules decide how long data is paid for")
    for b in (f"accelya-m4-{L}-{acct}", f"accelya-m5-{L}-{acct}", f"accelya-m8-{L}-refund-data-{acct}"):
        try:
            n = len(s3.get_bucket_lifecycle_configuration(Bucket=b)["Rules"])
            say("OK", "s3", f"{b}  {n} lifecycle rule(s)")
        except s3.exceptions.ClientError as e:
            code = e.response["Error"]["Code"]
            if code == "NoSuchLifecycleConfiguration":
                watch += say("WATCH", "s3", f"{b}  NO lifecycle rules: everything is kept (and paid for) forever")

    print("CloudWatch: custom metrics per metric-month, alarms per metric, dashboards beyond the free ones")
    metrics = cw.list_metrics(Namespace="Accelya/Refunds")["Metrics"]
    say("CHECK", "metrics", f"Accelya/Refunds: {len(metrics)} custom metric(s) (one per name x dimension set x value)")
    n_alarms = sum(len(p["MetricAlarms"]) for pre in (f"accelya-m8-{L}-", f"accelya-m9-{L}-")
                   for p in cw.get_paginator("describe_alarms").paginate(AlarmNamePrefix=pre))
    say("CHECK", "alarms", f"{n_alarms} alarm(s); a metric-math alarm is billed per metric it reads")
    print(f"{watch} WATCH line(s). Record each line's decision in day9/reviews/m9-cost-review.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
