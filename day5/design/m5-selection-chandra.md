# M5 Lab 1 - Lambda, Fargate or Glue?  (chandra, pair: shoaib)

Decide with the numbers, not the fashion. Lambda: max 15 min, max 10,240 MB memory, 250 MB unzipped zip package
(10 GB as a container image). Fargate: no time limit, up to 16 vCPU / 120 GB, per-second billing (1-minute minimum).
Glue (Spark): distributed, billed per DPU-hour (per second, 1-minute minimum); default job timeout 8 h on Glue 5.0+ (48 h on 4.0 and earlier), and any timeout must be under 7 days.
Note: W2 fits Lambda today as a container image. The question is what happens as it grows, and what a standalone nightly job needs.

## The three workloads

| # | Workload | Facts |
|---|----------|-------|
| W1 | Validate each ticket-issue file as it lands (Day 4) | 40-2,000 rows per file, < 5 s, triggered per file, all day; pure Python + boto3 |
| W2 | Nightly enrichment: validated CSV -> curated Parquet (today) | 600-60,000 rows per night, 1-10 min, once a day; needs pyarrow (native, ~100 MB) |
| W3 | Audit rebuild: 18 months of BSP history re-partitioned by settlement_date, joined with refunds | 40 GB, ~300 million rows, quarterly, 1-2 h on one machine |

## Decision table (fill every cell: fits / doesn't fit / why)

| Criterion | W1 | W2 | W3 |
|-----------|----|----|----|
| Duration vs limit | < 5 s - trivially inside Lambda's 15 min | 1-10 min - inside 15 min today, no headroom as volume grows | 1-2 h - 8-16x Lambda's hard cap, doesn't fit; fine for Fargate/Glue |
| Data volume and memory | 2,000 rows is MBs - any runtime | 60,000 rows ~ tens of MB - single node's RAM is fine | 40 GB / 300M rows + a join - beyond one task's comfortable memory; wants distributed partitions |
| Dependency weight | boto3 + powertools layer only - zip is fine | pyarrow ~100 MB native - needs a container image either way | Spark + connectors - Glue supplies the runtime |
| Concurrency / trigger shape | per-file S3 event, all day, 0-N concurrent - Lambda's native shape | one scheduled run per night - EventBridge cron; no per-event fan-out | one manual/scheduled run per quarter |
| Cost shape (idle, per run) | per-invocation ms billing, zero idle cost - cheapest by far at this size | once/day: Fargate 1-min-min per run ~ cents; Lambda similar today | quarterly: DPU-hours for 1-2 h vs holding or over-provisioning a task - DPU billing wins |
| Operational overhead | zero servers; DLQ + retry built in | task def + cluster already exist; still simple | Glue job is managed Spark - no cluster to own, scale-out is config not code |
| **Choice** | **Lambda** | **Fargate** | **Glue** |

## The one-line reason a reviewer would accept

- W1: a sub-5-second, per-file event workload is exactly Lambda's billing and trigger model - anything else pays idle or orchestration cost for nothing.
- W2: a standalone nightly job wants a run-to-completion container with headroom; Fargate has no time limit and takes the pyarrow image unchanged, while Lambda's 15-min/10-GB ceiling is already the growth cliff.
- W3: 40 GB / 300M rows with a join is a distributed problem - Glue's Spark parallelises it and you pay DPU-seconds only four times a year.

## What would flip W2 to a different choice?

- Back to **Lambda (container image)**: if nightly volume stays small (say < ~10 min and < ~4 GB) and the ops team wants zero clusters to own - same image runs on Lambda, triggered by EventBridge.
- Forward to **Glue**: if nightly volume approaches the point where one task's memory/time is tight (order ~100 GB or hundreds of millions of rows), distributed partitioning beats scaling one container vertically.
