# Part B · Improvement backlog (after the trainer critique)

Participant: `pravin1`

Draft written before the trainer critique, from the peer review `dc` wrote on me (17/24, `m10-review-of-pravin1.md`
on dc's branch), my own trace note (`day10/design/m10-trace-pravin1.md`) and what broke during the deploy. Row 14 is
for the trainer's points.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search → offer → PNR → ticket issue), replacing the seeded booking | scope | integration | L | yes |
| 2 | Remittance matched for capstone tickets (Day 5 settlement_recon), replacing projected settlement | scope | money | M | yes |
| 3 | **Re-run guard in `capstone_flow.py`.** A second `--run pravin1-d10-001` picks 6 new tickets, rewrites the SAME raw key, finds the OLD manifest and reports step 2 as passed, so two runs mix under one correlation prefix. The `finally:` block also overwrites `day10/runs/<run>.json` on a failed re-run. Fix: refuse if the run record exists or `HeadObject` on `raw/<file>` succeeds; write the record only on success | peer review (dc) fix 1, rows 1-3 | correctness | S | yes |
| 4 | **Bound and scope everything by the run.** Add a 14-day `ingest_dt` / `settlement_date` predicate to queries 11-15, so partition projection prunes instead of scanning all history. Make `replay.py` read only `archive/ingest_dt=<run date>` and the next day, and fingerprint only the run's keys (its event_ids, ticket_numbers and `decisions/` lines) instead of full table scans. Today any other traffic during a replay flips the verdict to CHANGED, and the cost grows with the history | peer review (dc) fix 2, rows 2 and 10 | cost / idempotency | M | yes |
| 5 | **One decision per ticket, chosen deterministically.** Replace `arbitrary()` in 13/14 with `max_by(..., cancellation_timestamp \|\| '\|' \|\| event_id)`, the R-STALE order. Make 15 "latest decision = MANUAL_REVIEW" with `age_hours` and `over_sla` (24 h). Add the cumulative check to 12 (SUM of APPROVEs per ticket > fare, after `DISTINCT` per event). Make 11's OVERLAP `count(DISTINCT decision‖rule‖amount) > 1`, so a Firehose at-least-once duplicate line isn't a false OVERLAP | peer review (dc) fix 3, rows 4, 5, 11 | money / reconciliation | S | yes |
| 6 | **Replay order and ids.** Send in `(pnr, cancellation_timestamp, event_id)` order, not event_id order, so two cancellations of one PNR replay in time order. Derive the tag from the time: a reused `--tag r1` within SQS's 5-minute dedup window is silently dropped and ends INCOMPLETE | peer review (dc) row 3 + smaller | ordering | S | yes |
| 7 | **Queue policy on `refund-events.fifo`.** Only the review and ops inboxes have one (`day8/template.yaml:274-277, 306-309`). Allow `sqs:SendMessage` only from the API role and one dedicated replay role; today any principal with an IAM grant bypasses the API key and the schema | self (walkthrough "who can send to the queue") | security | S | yes |
| 8 | **Finish Day 9 Lab 4 and show it.** Commit the `iam_review.py` output; replace `AWSLambdaBasicExecutionRole` on the processor role (`day4/template.yaml:58-59`) with a log policy scoped to its own log group; commit the `cost_check.py` output with a keep/change decision on every WATCH line (SageMaker endpoint and Fargate first) | peer review (dc) rows 9, 10 | security / cost | S | yes |
| 9 | **Prove the failure and human paths.** Drive one poison event (→ DLQ, trail query, written disposition) and one cold-model wave (→ R-NOMODEL → review inbox) through the capstone and commit the outputs. Push the missing Day 8 Lab 5 and Day 9 Lab 1 / 3 notes. This also exercises query 11's MISSING and OVERLAP branches, which were never hit | peer review (dc) rows 7, 11, 12 | failure paths / HITL | M | yes |
| 10 | **Replay horizon vs idempotency TTL.** A replay older than the idempotency record's `expires_at` re-decides against TODAY's ticket state and would emit an extra R-DUPREFUND / R-DUPPENDING (an OVERLAP in query 11). `replay.py` should refuse a window older than the TTL; beyond it, a rebuild from `archive/` with the decision's `pins` into fresh state, never a re-send to the live queue | self (trace note §3) | idempotency | M | yes |
| 11 | **Day 10 HITL review of my own capstone code**, kept on the branch: score `capstone_flow.py`, `replay.py` and the SQL on `docs/HITL_REVIEW_TEMPLATE.md` before merge. dc's REVISE ×3 caught the re-run bug that I shipped (row 3) | peer review (dc) row 12, "one thing they did better" | AI use | S | yes |
| 12 | **Deploy that survives a fresh account.** `deploy_estate.sh` failed m4 and m8 on first run: three parallel `sam deploy --resolve-s3` raced to create `aws-sam-cli-managed-default`. The rerun's m5 image push failed on the immutable `v1` tag and skipped the seed sync chained after it. Create the SAM bucket stack once before the parallel step, and skip the build when the tag already exists | self (Lab 0, 2026-12-09) | delivery | S | no |
| 13 | **Per-record log lines for exceptions only.** Keep the batch trace file-level for validated rows; log `record.quarantined` / `record.flagged` with pnr, ticket_number and source_line, so the rows someone has to chase are traceable from CloudWatch without per-row ingestion for the millions that are fine | self (trace note §1); dc called it out as better than theirs | traceability | S | no |
| 14 | `<trainer's critique>` | trainer | | | |

**From workshop to production, the three changes we would make first** (multi-account, CI/CD, SLOs or other):
1. **Multi-account with guard rails:** separate dev / staging / prod accounts under one organisation, with SCPs
   (region lock to us-east-1, no public S3, no `"Action": "*"`) instead of trusting each template. Each learner today
   shares one sandbox account, and the queue in #7 is only as safe as every other principal in it.
2. **CI/CD instead of laptop deploys:** every PR runs the golden tests, `check_logs.py` and the Day 9 checker. Merge
   then deploys with `CodeVersion` = the merged commit. Today `CodeVersion` is `git rev-parse --short HEAD` of whatever
   my laptop had checked out, including uncommitted copies of the given code, so a decision's `pins.code_version` can
   point at a commit that isn't the code that ran. That also removes #12.
3. **SLOs on the money path, alarms as burn rates:** for example, 99 % of cancellations decided within 60 s, 0 events in a DLQ
   older than 1 h, MANUAL_REVIEW decided within 24 h (query 15's `over_sla`), and a no_model budget per day. The Day 9
   alarms become SLO burn alerts, and only the money-stuck ones page at night.

**The prompt that worked best this course, and what made it better than the others** (context given, constraints,
an expected output, a test to pass): `<pravin1: your call>`. A candidate from Day 10: the capstone flow, where the
prompt carried the exact facts (column list, bucket keys, `validation_rules.json`, correlation-id format), a
constraint (validate every row locally before upload) and a test to pass (`--dry-run` must print 6 rows that pass).
The first output failed that test on R-12, which is exactly what the test was there to catch.
