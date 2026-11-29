# M5 Lab 1 - Lambda, Fargate or Glue?  (vishal, pair: <neighbour-id>)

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
| Duration vs limit | **Lambda fits**: < 5 s is ~0.5% of the 15-min limit. Fargate/Glue fit but their startup (tens of s for a task, ~10 s+ for Glue) is longer than the work itself. | **Lambda fits, with limited headroom**: 10 min worst case = 67% of 15 min, leaving 5 min. Linear growth of ~1.5x breaks it. Fargate: no limit. Glue: far under 8 h. | **Lambda doesn't fit**: 1-2 h is 4-8x the 15-min limit. Fargate fits (no limit). Glue fits (under the 8 h default) and parallelism cuts wall-clock time. |
| Data volume and memory | **Lambda fits**: ≤ 2,000 rows is KBs, streamed, so 128-256 MB is enough. | **Lambda fits**: ≤ 60,000 rows is tens of MB plus pyarrow buffers, well under the 2,048 MB sandbox cap (10,240 MB hard limit). | **Lambda doesn't fit**: 40 GB / 300 M rows plus a join exceeds both 10 GB of memory and 10 GB of /tmp. Fargate fits only if you chunk or spill carefully (120 GB max, and the join plus shuffle can be 2-3x the input). **Glue fits**: Spark spreads the shuffle across workers. |
| Dependency weight | **Lambda fits**: boto3 is in the runtime, so the package is tiny. | **Fits as a container image** (10 GB limit). As a zip/layer it's tight: pyarrow ~100 MB, plus numpy, against 250 MB unzipped. Fargate: any image. Glue: pyarrow ships with it. | Pyspark is built into Glue, so nothing to package. Fargate would need a pandas/polars/duckdb image. Lambda doesn't apply. |
| Concurrency / trigger shape | **Lambda fits**: S3 `ObjectCreated` → one invoke per file, scales out on its own, async retry built in. Fargate/Glue would need EventBridge → RunTask/StartJobRun per file, which is heavy for files that take < 5 s. | **Fits all three**: one scheduled run a day (EventBridge Scheduler). No fan-out, so Lambda's scaling gives no advantage. | Quarterly batch, run manually or on a schedule. **Glue fits** (scheduled trigger or StartJobRun). Fargate RunTask also fits. |
| Cost shape (idle, per run) | **Lambda fits**: no idle cost, billed per ms. About 5 s × 256 MB per file is a fraction of a cent. On Fargate, the 1-min minimum on a 5-s job means paying ~12x for idle time. | **Lambda**: no idle cost, ≤ 10 min/day at ~1-2 GB, cents per month. Fargate is close (per second, 1-min minimum is not an issue at 1-10 min). Glue's DPU minimum and startup overhead cost more for this little data. | **Glue**: no idle cost, roughly a few DPU-hours per quarter (for example 10 DPU × ~20-30 min). Fargate at 16 vCPU / 120 GB for 2 h costs about the same, but the risk sits with us if it runs out of memory and has to be re-run. Both are single-digit dollars per run. |
| Operational overhead | **Lambda lowest**: SAM function + S3 event, already built on Day 1 and Day 4. | **Lambda lowest** (SAM + image in ECR). Fargate adds a cluster, task definition, VPC/subnets and schedule. Glue adds a job, script in S3 and IAM role. | **Glue lowest for Spark-style work**: managed cluster, built-in repartition/partitionBy, job bookmarks/metrics. Fargate means we write our own out-of-core join and retry logic. |
| **Choice** | **Lambda** | **Lambda (container image)** | **Glue (Spark)** |

## The one-line reason a reviewer would accept

- W1: Each file is a < 5 s, KB-sized, boto3-only job triggered by S3 events. Lambda's per-file invoke, per-ms billing and zero idle cost fit it exactly; Fargate and Glue would cost more in startup time and minimum billing than the work itself.
- W2: 1-10 min on ≤ 60,000 rows fits within 15 min / 2 GB, and pyarrow fits in a container image. Lambda is the cheapest and simplest option today, but watch the 10-min worst case (67% of the limit).
- W3: 40 GB / 300 M rows with a join and a re-partition, taking 1-2 h, is 4-8x Lambda's time limit and over its memory. That is a distributed shuffle, and Glue does it natively with no idle cost for a quarterly run.

## What would flip W2 to a different choice?

- **Duration** (most likely): if the worst-case run trends past ~12 min (80% of 15 min), for example from row growth beyond ~1.2-1.5x of 60,000/night or extra enrichment lookups, move it to **Fargate** (EventBridge-scheduled ECS task, same image, no time limit).
- **Memory**: if enrichment needs more than the 2,048 MB sandbox cap (or approaches the 10,240 MB Lambda limit), for example because it loads large reference tables into memory, move it to **Fargate**, which goes up to 120 GB.
- **Data shape**: if W2 starts joining against history (multi-GB, such as the W3 refunds data) or volume grows to millions of rows a night, move it to **Glue**. At that point it's a distributed join and should share W3's Spark job and tooling.
- **Packaging**: if we're forced back to a zip/layer and pyarrow + numpy + other dependencies exceed 250 MB unzipped, the options are to stay on the container image or move to Fargate/Glue (Glue ships pyarrow).
- **Sandbox quota**: if the course's ≤ 10 Lambda functions budget runs out, a scheduled Fargate task or Glue job doesn't count against it.
- **No flip on cost alone**: at once a day and ≤ 10 min, Lambda and Fargate cost about the same, so cost by itself is not a reason to move.
