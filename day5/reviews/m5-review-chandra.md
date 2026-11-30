# M5 review - chandra reviewing chandra (branch day5-chandra)

| # | Dimension | Score 1-5 | Evidence (file:line or command output) |
|---|-----------|-----------|----------------------------------------|
| 1 | Selection: each choice backed by a number from the table | 4 | `day5/design/m5-selection-chandra.md` — W1 Lambda (sub-5s, per-file event), W2 Fargate (nightly run-to-completion, pyarrow ~100 MB, no 15-min ceiling), W3 Glue (40 GB / 300M rows distributed). All cells filled; one-line reasons cite the numbers. Docked one: the "flip" triggers are directional, not quantified thresholds. |
| 2 | Dockerfile: pinned slim base, cache order, non-root, nothing extra copied | 5 | `day5/job/Dockerfile` — `python:3.12.12-slim` from ECR Public, requirements before code, `--no-cache-dir`, only `enrich.py` + `ref/` copied, `USER job`, exec-form ENTRYPOINT. `check_dockerfile.py` → **8/8**. |
| 3 | Run evidence: STOPPED, exit 0, logs CONFORMANT, 30 lines with the run's correlation_id | 5 | Task `2b06f324` on cluster `accelya-m5-chandra`: `STOPPED, exit 0, "Essential container in task exited"`. `task_logs.py \| check_logs.py` → **CONFORMANT, 30 application lines**; `grep -c chandra-d5-001` → **30**. |
| 4 | Data: 606 in = 606 out, 7 partitions, money still decimal(12,2) | 5 | `curated/ticket_issue/` → 7 partition folders (`settlement_date` × `airline_code`); manifest `rows_in 606 rows_out 606 balanced True`. Schema `01_create_curated.sql: fare_amount decimal(12,2)`; recon summary shows decimal totals (27,238,856.85). |
| 5 | Queries: check_recon 2/2, view derives its cut-off, no hard-coded date | 5 | `check_recon.py` → **2/2**: unmatched = 5 rows matching the key; view = 608 rows, one per ticket_number. Cut-off is `(SELECT max(remittance_date) FROM remittance)` in `11_settlement_recon.sql` — no literal date. |

**Logging contract conformance (mandatory):** pass — `task_logs.py $TASK | python3 day2/scripts/check_logs.py -` → `Logging contract v1.1 · 30 application lines checked / CONFORMANT`.

**Verdict:** approve — all five dimensions verified against live run evidence, not just files.

**The one fix that matters most:** nothing blocking. Nit: the `metadata.missing`-style guard for absent `CORRELATION_ID` is minted inside `enrich.py` — worth one line in the task-run docs so an operator knows the id is optional-but-recommended. (Provisional note: this is a self-review; per H5 a non-author reviewer should repeat it.)
