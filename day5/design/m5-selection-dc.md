# M5 Lab 1 - Lambda, Fargate or Glue?  (dc, pair: <neighbour-id>)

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
| Duration vs limit | **Lambda fits**: < 5 s vs 15 min | Lambda fits today (10 min of 15), but a 10x volume growth breaks it; Fargate has no limit | **Lambda doesn't fit**: 1-2 h > 15 min. Fargate and Glue both fit |
| Data volume and memory | a few MB per file: 256 MB Lambda | up to 60k rows, whole dataset rebuilt: fits 2-4 GB on either | 40 GB / 300M rows: past Lambda's 10 GB; a large Fargate task (up to 120 GB) or Glue workers |
| Dependency weight | boto3 only: a small zip | pyarrow ~100 MB native: past the 250 MB zip budget with the rest, so it needs an image either way | pyarrow or Spark: image (Fargate) or built in (Glue) |
| Concurrency / trigger shape | an S3 event per file, bursts 00:00-03:00 IST: Lambda scales per file for free | one scheduled run a night, no concurrency | quarterly and run by hand; single run |
| Cost shape (idle, per run) | billed per ms, nothing when idle; Fargate would charge a 1-min minimum and 30-60 s cold start per file | cents per night on either; Fargate per second | Fargate: one task × 2 h; Glue: DPU-hours with a minimum of 2 DPUs, more expensive, but faster if distributed |
| Operational overhead | lowest: S3 trigger, async retries, DLQ (built on Day 4) | Fargate: an image + task definition + schedule; same image runs locally | Fargate: the same tooling as W2; Glue: a new runtime (Spark) to learn and test |
| **Choice** | **Lambda** | **Fargate** | **Fargate** (one large task); Glue only if it must finish faster than one machine allows |

## The one-line reason a reviewer would accept

- W1: A 5-second, per-file, dependency-free job is exactly Lambda's shape: per-ms billing and a native S3 trigger, where Fargate would add a minute of start-up and minimum charge to every file.
- W2: A standalone nightly job with a ~100 MB native dependency that rebuilds the whole curated set and is heading toward the 15-minute limit belongs on Fargate: no time limit, the same image runs locally and in AWS.
- W3: 1-2 hours on 40 GB rules out Lambda. A single quarterly run fits one large Fargate task with the same image and tooling as W2, cheaper and simpler than introducing Spark.

## What would flip W2 to a different choice?

- **To Lambda (container image):** the job becomes incremental (process only the new business_date, not a full rebuild), so it stays well under ~5 minutes even as volume grows, or it must run per file right after validation instead of nightly.
- **To Glue:** volume grows past what one task handles in the nightly window (tens of GB), or we need Spark joins across the 18-month history every night.
