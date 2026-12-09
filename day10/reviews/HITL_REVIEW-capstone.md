# HITL_REVIEW: day10 capstone (capstone_flow.py, replay.py, sql/11-15)

> Template: `docs/HITL_REVIEW_TEMPLATE.md`. One score table per artefact (the template is per artefact). These are
> AI-written artefacts reviewed BEFORE merge; scores are on the evidence below, not on "it ran once".

**Artefacts:** `day10/capstone/capstone_flow.py` · `day10/capstone/replay.py` · `day10/capstone/sql/11-15_*.sql`
**Reviewer:** `dc` (draft prepared with Claude Code: every score and finding to be confirmed by dc)
**Date:** 2026-12-09
**Module:** M10
**Lab:** lab-1, lab-2, lab-3

**Logging contract (Day 2):** N/A for the three artefacts themselves: they are operator CLIs that emit no service log
lines (they `print`). The services they drive (m4 processor, m5 enrich, m8 decider) are the ones covered by the
contract; their lines carried this run's correlation ids end to end (`insights.py trace`, m10-trace-dc.md §1).

---

## 1. `day10/capstone/capstone_flow.py`

| Dim            | Score | Evidence (one line per dim) |
|----------------|-------|-----------------------------|
| Correctness    | 2 | Lab 1 spec, all 6 steps, run `dc-d10-001` live: validated=6, task exit 0, HTTP 200 ×6. Failure branches coded but never exercised |
| Security       | 2 | No secrets in code (`KEY`, `API` from env); synthetic passenger name and email; no fare or PII printed. Uses the caller's credentials (no role of its own) |
| Observability  | 1 | `print` progress, no JSON lines; it does set `<run>-batch`, `<run>-job` and `<run>-<PNR>`, which make the services traceable |
| Scalability    | 1 | **NOT idempotent per run id** (see finding C1); bounded (6 rows, one full scan of the ticket table) |
| Cost           | 2 | Right services (S3 trigger, one Fargate task, API); one full `TICKETS` scan per run grows with the table |
| **TOTAL**      | 8/15 | **REVISE** |

**C1 (Correctness/Scalability, real bug):** `capstone_flow.py --run dc-d10-001` run a SECOND time:
1. `pick()` skips tickets that already have a decision, so it picks 6 *different* tickets.
2. It writes them to the *same* file name, `ticket_issue_AI_<date>_<run>.csv`.
3. The processor only skips a file whose sha256 matches (`day4/src/processor/service.py:102-106`). This file's content differs, so it reprocesses and overwrites `validated/` in `$B4`. `wire()` then overwrites it in `$B5`.
4. The run's first 6 tickets vanish from `curated_tickets`. Query 12 would then flag their decisions as `NO_ISSUED_TICKET`, and query 13 would show the wrong tickets.

**Fix:** refuse to start if `day10/runs/<run>.json` or `s3://$B4/raw/<file>` already exists. A new run needs a new run id.

**C2 (Observability):** no machine-readable output. **Fix:** besides the human lines, write each step's result as one JSON line
(ts, step, correlation_id, status, counts) to `day10/runs/<run>.jsonl`.

## 2. `day10/capstone/replay.py`

| Dim            | Score | Evidence |
|----------------|-------|----------|
| Correctness    | 2 | Lab 3 spec: archive → FIFO (group = PNR, new dedup id, filterable cid), waits for all outcomes, fingerprints before/after; live: 6/6 `duplicate_skipped`, UNCHANGED. Only the happy path seen |
| Security       | 2 | Sends straight to SQS with the caller's credentials, bypassing the API and schema, as the lab intends. No bodies printed. In production this needs a dedicated replay role (backlog #3) |
| Observability  | 1 | `print` only; writes a JSON result file (`day10/runs/<run>-replay.json`), but no correlated log lines of its own |
| Scalability    | 1 | Reads **all** of `archive/` (every day, every run) into memory, and scans **all** of `IDEM` and `TICKETS` |
| Cost           | 1 | The same: the S3 GETs and DynamoDB read units of each replay grow with the whole history, not with the run |
| **TOTAL**      | 7/15 | **REVISE** |

**R1 (Scalability/Cost):** `originals()` lists `archive/` with no date bound. **Fix:** read only `archive/ingest_dt=<run date>/` and the next day, taking the date from `day10/runs/<run>.json`.

**R2 (Correctness, false alarm risk):** the fingerprint covers the whole tables, so any other traffic during the replay
makes the verdict CHANGED. That's safe (it errs toward failing), but it isn't the claim. **Fix:** fingerprint only this run's keys: `event_id`s for `IDEM` and `decisions/`, `ticket_number`s for `TICKETS`. This also removes the full scans.

## 3. `day10/capstone/sql/11-15_*.sql`

| Dim            | Score | Evidence |
|----------------|-------|----------|
| Correctness    | 2 | Matches by `event_id` (not count); statuses OK/MISSING/EXTRA/OVERLAP; only APPROVE deducted; per-currency totals; 12 also flags currency mismatch and missing ticket. Live: 6 OK, 0 rows, totals add up (112979.50 - 30154.94 = 82824.56). MISSING/EXTRA/OVERLAP never exercised |
| Security       | 2 | Read-only, in the m10 workgroup; no passenger columns exist in the tables |
| Observability  | 2 | `athena10.py` prints the query id + bytes scanned for every query, so each result is citable |
| Scalability    | 1 | `archive` and `decisions` have **no `ingest_dt` filter**, so every query scans every partition since 2026-11-01. Fine at 6 rows, linear in history |
| Cost           | 1 | Same: the scan grows daily (the workgroup's 100 MB cut-off would start failing the queries before the bill hurts) |
| **TOTAL**      | 8/15 | **REVISE** |

**S1 (Scalability/Cost):** add `AND ingest_dt >= '<run date>'` to every `archive` and `decisions` read (partition
projection then prunes). `athena10.py` substitutes only `{run}`, so either derive the date from the run (or a
`{date}` placeholder), or bound it to the last N days.

**S2 (Correctness, small):** 13/14 take the decision with `max_by(..., cancellation_timestamp)`. That's right for one cancellation per
ticket, but a tie (two events with the same timestamp) picks an arbitrary one. **Fix:** order by `(cancellation_timestamp, event_id)`, the same
order `decide()` uses for R-STALE.

---

## If REVISE: what to change

1. **Correctness / Scalability**: C1, refuse to re-run an existing run id (the only finding that can corrupt data).
2. **Scalability / Cost**: R1 + S1, bound replay and SQL to the run's `ingest_dt` partitions; R2, fingerprint only the run's keys.
3. **Observability**: C2, a JSON-lines record per step; keep the human output.

**Next iteration prompt addition:** "Every script must be safe to run twice with the same arguments (refuse or no-op,
never overwrite a different result), and every S3 / Athena / DynamoDB read must be bounded to the run's own keys or
partitions: say how in a comment."

---

*Pass bar: ≥12/15 AND every dim ≥2. All three artefacts are REVISE: they meet the lab and passed live, but none is
production-shaped yet. C1 is the one to fix before anyone re-runs the flow.*

---

## Iteration 2: fixes applied and re-verified (2026-12-09)

| Finding | Fix | Verified by |
|---|---|---|
| C1 re-run overwrites a run | `refuse_used_run()`: exits before any write if `day10/runs/<run>.json` OR `s3://$B4/raw/<file>` exists | `--run dc-d10-001` again -> refused on the local record; record hidden -> refused on the S3 object; exit 1 both times, nothing written |
| C2 no machine output | `Journal`: one JSON line per step to `day10/runs/<run>.jsonl` (ts, run, step, correlation_id, status, counts) | `replay.py` wrote 5 lines (read, before, sent, outcomes, verdict); `capstone_flow.py` writes 6 + 1 per cancellation |
| R1 replay reads all of archive/ | reads `archive/ingest_dt=<run date>/` + the next day only; run date from `day10/runs/<run>.json` or `--date` | replay `dc-d10-001-replay-081430`: 6 originals found in the bounded partitions |
| R2 whole-table fingerprint | `BatchGetItem` on the run's `event_id`s (IDEM) and `ticket_number`s (TICKETS); `decisions/` lines of the run's event_ids in run date / next day / today | before == after: idempotency 6 `be6be13c…`, tickets 6 `92d9ad31…`, decisions 6 `8685b5fa…`; 6/6 `duplicate_skipped` -> UNCHANGED |
| S1 SQL unbounded scan | every `archive`/`decisions` read: `ingest_dt >= current_date - 14 days`; `curated_tickets`: `settlement_date` bound too | all 5 queries re-run: same rows, same totals (6 OK; 0 over-refund; net 82824.56; 1 open review) |
| S2 latest-decision tie | `max_by(..., cancellation_timestamp \|\| '\|' \|\| event_id)`: the R-STALE order | 13/14 unchanged results |

| Artefact | Corr | Sec | Obs | Scal | Cost | Total | Verdict |
|---|---|---|---|---|---|---|---|
| `capstone_flow.py` | 2 | 2 | 2 (JSON journal + classified exits) | 2 (re-run refused, bounded) | 2 | **10/15** | REVISE (every dim ≥2; total < 12) |
| `replay.py` | 2 | 2 | 2 (JSON journal + result file) | 2 (run-bounded reads, idempotent by design) | 2 (cost per replay ∝ run, not history) | **10/15** | REVISE (every dim ≥2; total < 12) |
| `sql/11-15` | 2 | 2 | 2 | 2 (partition-bounded) | 3 (bounded + bytes scanned printed per query = cost per run measurable) | **11/15** | REVISE (every dim ≥2; total < 12) |

**Why still REVISE (honest):** every dimension is now ≥2, but the pass bar also needs ≥12. The 3-anchors still missing:
- **Correctness 3 = edge cases *tested*.** Only the happy path and the C1 refusal have been exercised. Needed: offline unit tests for `pick()` (no high-value left, too few bookings), `check_rows()` (a row that quarantines), and `refuse_used_run()`; plus SQL fixtures that produce MISSING, EXTRA and OVERLAP rows.
- **Scalability 3 = tested at 10× scale:** a 60-ticket run, reconciled and replayed.

Those two would take each artefact to 12-13/15 = PASS. They're Lab-time extensions; the data-corruption risk (C1) is closed.

---

## Iteration 3: checked against REFERENCE_ARCHITECTURE.md and service-boundary-6q.md (2026-12-09)

**This review missed a real bug in iteration 1:** 11's OVERLAP counted `DISTINCT decision_id`, but
`decision_id = event_id` (§6 step 5g), so it was always 1 and OVERLAP could never fire. Checking against the
reference, not just against the lab text, found it.

| Finding | Reference | Fix | Verified |
|---|---|---|---|
| O1 OVERLAP could never fire | §9.3, step 5g | count distinct `(decision, refund_rule_id, refund_amount)` per event_id | 6 OK after 3 deliveries each (duplicates identical by design) |
| O2 over-refund checked per decision only | hop 8: approved **sum** per ticket <= fare | + `APPROVED_SUM_ABOVE_FARE` (sum of DISTINCT approvals per ticket) and `CURRENCY_MISMATCH` | 0 rows |
| O3 open reviews included closed ones, no age | H2: REVIEW > 24 h, listed until closed | latest decision per ticket = MANUAL_REVIEW; `age_hours`, `over_sla` | BBCJCE, 0 h, false |
| O4 settlement not per date | hop 8: per business_date + currency, APPROVE | 14 per settlement_date + currency; new 16 = refunds per business_date | 16 = 30154.94 = 14's refunds |
| O5 replay order / dedup id | hop 10: sort `(pnr, cancellation_timestamp, event_id)`, dedup `rp-<run_id>-<event_id>` | both, as the reference says | replay `dc-d10-001-replay-083523`: sent in PNR order, 6/6 duplicate_skipped, UNCHANGED |
| O6 Firehose at-least-once | hop 6: count DISTINCT event_id | DISTINCT in 12, 15, 16 | – |

Six-question answers for the new hops: `day10/design/m10-boundaries-dc.md`. Its findings that are not code in these
artefacts went to the backlog: no dedicated roles (#10), the batch -> job id isn't propagated (#11), API 200 vs 202 (#12),
no queue policy (#3).

Scores after iteration 3 are unchanged (`sql/11-16` 11/15, `replay.py` 10/15, `capstone_flow.py` 10/15). O1-O6 were
correctness gaps inside "2 = matches spec": the spec is now the reference architecture, not just the lab text.
Correctness 3 still needs the edge cases TESTED, and O1 shows why: a MISSING/EXTRA/OVERLAP fixture would have caught it
on day one.
