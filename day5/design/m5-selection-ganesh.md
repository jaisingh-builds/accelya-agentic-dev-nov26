# M5 Lab 1 - Lambda, Fargate or Glue?  (ganesh, pair: <neighbour-id>)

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
| Duration vs limit | Fits Lambda: < 5 s, well under the 15-min cap | Fits Lambda container or Fargate: 1-10 min is inside the 15-min Lambda limit; pyarrow package size is the binding constraint | Doesn't fit Lambda: 1-2 h exceeds the 15-min limit; fits Fargate (no time limit) and Glue (8 h default timeout on 5.0+) |
| Data volume and memory | Fits Lambda: 40-2,000 rows per file, tiny memory; 128 MB is enough | Fits Fargate or Lambda container: 60,000 rows/night + pyarrow ~100 MB, both runtimes handle it comfortably | Doesn't fit Lambda: 40 GB / 300 M rows requires distributed memory; Glue Spark distributes across DPUs; a single Fargate task would need 120 GB+ and be slow |
| Dependency weight | Fits Lambda zip: pure Python + boto3, well under the 250 MB unzipped limit | Doesn't fit Lambda zip: pyarrow native binaries ~100 MB approach the zip limit; fits Fargate container image or Lambda container image (10 GB) | Fits Glue: Spark + pyarrow available natively on Glue 5.0 without packaging; Fargate needs a large custom image with no built-in Spark |
| Concurrency / trigger shape | Fits Lambda: S3-event per file, natural per-file fan-out invocations, fires continuously all day | Fits Fargate: single nightly scheduled ECS run; no per-event concurrency needed | Fits Glue: quarterly batch, single job submission, no event trigger; Fargate possible but provides no Spark-level data parallelism |
| Cost shape (idle, per run) | Fits Lambda: pay per invocation × < 5 s; zero idle cost between files | Fits Fargate: 1-10 min once/day, per-second billing with 1-min minimum; near-zero idle cost | Fits Glue: per DPU-hour billed per second (1-min minimum); quarterly frequency keeps total cost low; Fargate at 1-2 h single task is comparable but slower |
| Operational overhead | Low: no cluster, no image registry; S3 event trigger wired via SAM | Moderate: ECR image + task definition + ECS cluster + EventBridge scheduled rule; this infrastructure is already built in the Day 5 stack | Low for Glue: fully managed Spark, no cluster operations, job defined in SAM/CloudFormation; Fargate would need manual Spark setup and large image maintenance |
| **Choice** | **Lambda (zip)** | **Fargate** | **Glue (Spark)** |

## The one-line reason a reviewer would accept

- W1: Pure Python + boto3, < 5 s, per-file S3 trigger — Lambda zip is the lowest-overhead exact fit with zero idle cost.
- W2: pyarrow native binaries exceed the Lambda zip limit, the job runs once a day for up to 10 min, and the Day 5 stack already provides ECS + ECR infrastructure — Fargate container is the natural choice.
- W3: 40 GB / 300 M rows in 1-2 h requires distributed Spark parallelism that only Glue provides natively; Lambda and single-node Fargate cannot process this volume within acceptable time or memory bounds.

## What would flip W2 to a different choice?

- **Flip to Lambda container**: if the pyarrow dependency were replaced by a pure-Python Parquet writer (e.g. `fastparquet` without native extensions), the job would fit a Lambda zip and avoid ECS/ECR overhead entirely.
- **Flip to Glue**: if nightly row counts grew beyond ~5 M rows (approaching single-node memory limits) or processing time consistently exceeded 10 min, moving to Glue Spark would distribute the work without changing the schedule.
