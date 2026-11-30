# M5 Lab 1 - Lambda, Fargate or Glue?  (shrivatsa, pair: raghib)  - DRAFT, to be challenged by the pair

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
| Duration vs limit | Fits Lambda: under 5 s vs 15 min. Measured on Day 4: 140-260 ms warm, about 570 ms cold (billed about 1.1 s with init). | Fits Lambda today (1-10 min vs 15 min) but with little headroom if nightly volume grows. Fargate has no limit. | Lambda no: 1-2 h vs 15 min. Fargate fits (no limit). Glue fits (default 8 h timeout). |
| Data volume and memory | 40-2,000 rows. Day 4 peaked at 95 MB of 256 MB. Fits. | 600-60,000 rows. Small; whole dataset rebuilt every run. Task definition uses 0.5 vCPU / 1 GB. Fits either. | 40 GB, about 300M rows, joined with refunds. Too big for Lambda. One Fargate machine (up to 120 GB) is possible but a join and re-partition of this size is the shuffle work Spark is built for. |
| Dependency weight | Pure Python + boto3 and the Powertools layer. Light. | pyarrow is a native dependency (about 100 MB). Fits a Lambda container image, but it is the reason the job needs its own image. | Spark/Glue brings its own runtime and libraries. Nothing to package. |
| Concurrency / trigger shape | One event per file, all day, many in parallel. S3 triggers Lambda natively and scales out per file. | One scheduled run a day, no fan-out. A scheduled task fits. | Quarterly, run by hand or schedule. No trigger shape needed. |
| Cost shape (idle, per run) | Pay per millisecond, zero idle. Fargate/Glue would bill a 1-minute minimum per file, many times a day. | One short run a day. Fargate bills per second with a 1-minute minimum: cents a month. Lambda would be cheaper still, so cost does not decide this one. | Quarterly, so idle cost is zero for all three. A 1-2 h run on Glue DPUs vs one large Fargate task: similar order, compare with the pricing calculator before committing. |
| Operational overhead | Lowest. We ran it on Day 4. | Medium: a Dockerfile, an ECR repo, a task definition and immutable tags. | Low for the cluster (managed), but needs Spark code and a Glue job definition. |
| **Choice** | **Lambda** | **Fargate** | **Glue (Spark)** |

## The one-line reason a reviewer would accept

- W1: Lambda, because it is small, event-per-file and pure Python, so it needs no servers and costs nothing when idle; Fargate or Glue would pay a 1-minute minimum on every file.
- W2: Fargate, because it is a standalone nightly job with a heavy native dependency (pyarrow) that rebuilds the whole dataset each run, and Fargate gives it a custom image with no 15-minute ceiling as volume grows. Lambda would also work today, so this is about headroom and ownership, not necessity.
- W3: Glue (Spark), because re-partitioning and joining 300 million rows is distributed shuffle work that must scale beyond one machine, and quarterly use means paying only while it runs.

## What would flip W2 to a different choice?

- **To Lambda:** if the job stays under a few minutes with a comfortable margin, pyarrow in a container image is acceptable, and the team does not want to run a separate task and image pipeline. This is the strongest argument against my choice.
- **To Glue:** if nightly volume grows from tens of thousands to many millions of rows, or the job starts joining against large datasets, so one 0.5-1 vCPU task is no longer enough.
- **To a different trigger:** if it had to run per file as files land, instead of nightly, it would go back toward Lambda.

## Weakest points to expect from the neighbour

- W2 as Fargate is the easiest choice to attack: today's numbers fit Lambda. The defence is headroom and that the job is its own deployable unit, not that Lambda cannot do it.
- W3 as Glue is attackable from the other side: the facts say it fits "1-2 h on one machine", so a single large Fargate task is a credible alternative. The defence is the join and re-partition at 300M rows, and that this is exactly what Spark is for.
