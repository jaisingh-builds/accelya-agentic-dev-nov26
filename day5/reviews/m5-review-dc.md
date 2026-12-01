# M5 review - dc reviewing dc (branch feature/my-branch-deepak-day5)

> Self-review: no neighbour's branch was available, so the author reviews their own work against the same rubric.
> Standard sandbox account ...9883, stack `accelya-m5-dc`, reviewed 2026-12-01.

| # | Dimension | Score 1-5 | Evidence (file:line or command output) |
|---|-----------|-----------|----------------------------------------|
| 1 | Selection: each choice backed by a number from the table | 4 | `day5/design/m5-selection-dc.md`: W1 Lambda (< 5 s vs 15 min, boto3 only), W2 Fargate (1-10 min heading to the 15-min limit, pyarrow ~100 MB), W3 Fargate (1-2 h, 40 GB rules out Lambda). Each choice cites a number. -1: W3's Glue vs one-Fargate-task cost isn't quantified (no DPU-hour vs task-hour figure) |
| 2 | Dockerfile: pinned slim base, cache order, non-root, nothing extra copied | 5 | `check_dockerfile.py`: **8/8**. `public.ecr.aws/docker/library/python:3.12.12-slim`; `COPY requirements.txt` + `pip install --no-cache-dir` before `COPY enrich.py` / `ref/`; `USER enrich` (uid 10001, confirmed with `os.getuid()` in the image); exec-form `ENTRYPOINT`; no ENV for BUCKET/LEARNER_ID |
| 3 | Run evidence: STOPPED, exit 0, logs CONFORMANT, 30 lines with the run's correlation_id | 5 | task `6480167589f3435f96cfa4e5d369dc29`: `STOPPED 0 Essential container in task exited`; `task_logs.py \| check_logs.py -`: `Logging contract v1.1 · 30 application lines checked CONFORMANT`; `grep -c dc-d5-001`: **30** |
| 4 | Data: 606 in = 606 out, 7 partitions, money still decimal(12,2) | 5 | manifest: `606 606 balanced True 7 partitions`; `SHOW PARTITIONS ticket_issue`: 7 rows; `01_create_curated.sql`: `fare_amount decimal(12,2)`; `remittance.remitted_amount decimal(12,2)` |
| 5 | Queries: check_recon 2/2, view derives its cut-off, no hard-coded date | 5 | `check_recon.py`: **2/2** (unmatched 5 rows match the key; view 608 rows, one per ticket: MATCHED 351 · NOT_DUE 247 · MISSING_REMITTANCE 5 · AMOUNT_MISMATCH 3 · UNKNOWN_TICKET 2). `11_settlement_recon.sql`: cut-off from `max(remittance_date)` in a CTE, no date literal; decimal compared directly with `<>`, no `double`/`round()` |

**Logging contract conformance (mandatory):** **pass** - evidence: `python3 day5/scripts/task_logs.py $TASK | python3 day2/scripts/check_logs.py -` -> `Logging contract v1.1 · 30 application lines checked` / `CONFORMANT`, and all 30 lines carry `correlation_id` `dc-d5-001`.

**Verdict:** approve

**The one fix that matters most:** the view's join assumes `ticket_number` is unique on each side (true for this fixture,
stated in the file header). A real BSP file can carry two lines for one ticket (a remittance plus an adjustment), and
the FULL OUTER JOIN would then double-count `fare_amount` in the summary finance signs off. Before Module 10 reuses
the view, aggregate remittance per `ticket_number` (`sum(remitted_amount)` grouped by ticket) and add a grain check
(`count(*) = count(DISTINCT ticket_number)`) to `check_recon.py`.

Other notes:
- Partition pruning on this fixture is small (`04`: scanned=1470 bytes vs `05`: 1288 bytes, the same 179 tickets / 8,836,958.12),
  because Athena reads only Parquet footers and the needed column chunks of tiny files. The saving grows with data size.
- `12_recon_summary.sql`: `MISSING_REMITTANCE` 5 tickets / 225,609.23 due and unpaid, and `UNKNOWN_TICKET` 2 lines / 60,710.75
  paid for tickets we don't know. These are the two lines finance must chase first.
