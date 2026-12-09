# Part B · 5-minute walkthrough (one per participant)

Participant: `vishal`  ·  Run shown: `vishal-d10-001`  ·  Branch: `day10-vishal` (Part A commit `7804061`)

> Live estate: account `590183707269`, re-run 16:08Z. Numbers below are from this run. The first run (expired sandbox)
> is quoted only where it differs: it is the R-NOMODEL evidence.

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | `env.sh` output, `alarms.py` |
| 1-2 | One ticket, issue to projected settlement | the `insights.py trace` output for your PNR + its row in your settlement query |
| 2-3 | Every event ID accounted for | your reconciliation: every event ID OK; no over-refund |
| 3-4 | Two claims: idempotent replay and determinism | all replay outcomes + state unchanged; `determinism 3/3` |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | your backlog's top item |

---

## 0-1 · The estate and the scope

**Say:** One run, six AI tickets, through five modules:
- **m4 batch:** S3 `raw/` → Lambda processor → `validated/` + manifest (19 rules).
- **m5 container:** ECS Fargate `enrich` → curated Parquet, partitioned by settlement_date and airline.
- **m6/m7 events:** API Gateway → SQS FIFO (group = PNR) → decider Lambda: archive, idempotency, rules, commit.
- **m8 model:** SageMaker `refund-risk-v1` scores APPROVEs only. A human decides every hold, and the model never refuses a refund.
- **m10:** Athena over the archive, decisions and curated tables.

**Scope, out loud:** the booking is **seeded** from `bookings.json`; there are no booking events. Settlement is **projected**: fare issued minus approved refund, with no remittance matched. Both are backlog items 1 and 2.

**Show:**
```bash
source day10/scripts/env.sh vishal      # batch / container / events / capstone names, MV=refund-risk-v1
python day9/scripts/alarms.py           # alarms + runbook lines (row 8; dashboard is on the day9-vishal branch)
```

## 1-2 · One ticket, issue to projected settlement: EQG4Z3 `098-7700000210`

```bash
python day9/scripts/insights.py trace 30 --run vishal-d10-001          # hops 1-3 (file / job level)
python day9/scripts/insights.py trace 30 --run vishal-d10-001-EQG4Z3   # hops 4-5 (this PNR)
python day10/scripts/athena10.py day10/capstone/sql/13_settlement.sql --run vishal-d10-001
```

| Hop | Time (UTC) | message | correlation_id |
|---|---|---|---|
| s3 raw → processor | 16:08:53 | `file.received` | `vishal-d10-001-batch` |
| processor → validated/ | 16:08:53 | `zone.written` (6 validated, balanced) | `vishal-d10-001-batch` |
| enrich → curated/ | 16:09:19 | `job.finished` (exit 0) | `vishal-d10-001-job` |
| decider → sagemaker | 16:10:03 | `inference.scored` (auto_approve) | `vishal-d10-001-EQG4Z3` |
| sqs → decider | 16:10:03 | `refund.decided` APPROVE R-FLEX | `vishal-d10-001-EQG4Z3` |
| settlement (Athena) | – | fare 7083.99 − approved 7083.99 = **net 0.00, FINAL** | – |

**Say:** one correlation-id prefix finds the whole run in CloudWatch alone. Hops 1-3 are per file, not per PNR. That's a deliberate choice: the logging contract keeps PNR lists out of logs, and `source_key` + `source_line` in the curated table link the ticket to its file.

## 2-3 · Every event ID accounted for

```bash
python day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql   --run vishal-d10-001
python day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run vishal-d10-001
python day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql --run vishal-d10-001
bash day9/scripts/queues.sh
```

- **11 reconcile:** 6 of 6 **OK**, matched on `event_id` with a FULL OUTER JOIN between the archive and decisions. Nothing MISSING, EXTRA or OVERLAP.
- **12 over-refund:** **0 rows**. No refund is above the issued fare or the fare on the event.
- **14 totals (INR):** gross 107,054.99, approved refunds 38,096.06, **net 68,958.93**. 1 review is open (F6CCJF R-HIGHVALUE) with **63,520.00 awaiting review**; that amount isn't deducted. 5 APPROVE, 0 REJECT.
- **Same tickets, different outcome:** in the first run GEL975 and CVMQ9S were R-NOMODEL (model timeouts), giving 3 open reviews and net 79,058.62. In this run all 5 scored and they are APPROVE R-SAVER. The rules are deterministic, but the outcome also depends on endpoint latency.
- **Queues and DLQs:** all at 0 visible and 0 in flight.

## 3-4 · Two claims, kept apart

```bash
python day10/capstone/replay.py --run vishal-d10-001 --replay rp2   # rp1 already used in this account
python day10/tests/run_tests.py
```

- **Replay idempotency (this state):** the 6 archived bodies were sent again with a **new** dedup ID each, so SQS FIFO deduplication didn't catch them.
  - Outcomes: **6 of 6 `refund.duplicate_skipped`** (rp1 in this account; rp1 and rp2 in the first run, same result).
  - Hashes of the idempotency table, the ticket table and `decisions/` were **identical** before and after (sha `636b3312…` / `8af15751…` / `d9417abd…`). Verdict: **UNCHANGED**.
  - Reconcile afterwards: each event archived 2 times, decided once.
- **Fresh-state determinism (local):** `determinism 3/3 → DETERMINISTIC`. `decide()` is pure, and the rules, reference data, code and model versions are pinned on every decision.
- Golden suites: `decide 24/24, risk 23/23, decider 35/35 → READY TO DEPLOY`.

## 4-5 · Before production, and the AI output I trusted least

**Change first:** **R-NOMODEL after warm-up.** 2 of 6 model calls (GEL975, CVMQ9S) hit `ReadTimeoutError` at 2000 ms right after `invoke_model.py --warm`. The fallback was safe, but 2 of the 3 open reviews are infrastructure noise, not policy, and that's human workload created by a cold endpoint. Fix: size the timeout from p99 inference latency, keep warm capacity (or use serverless with a minimum), and re-score R-NOMODEL decisions once the endpoint is healthy.

**AI output I trusted least:** the first `replay.py` claimed the replay "worked" from the send step alone. It used `/aws/lambda/...` from the environment, which Git Bash had rewritten into a Windows path, and it crashed after sending, before any outcome was counted. I didn't accept a verdict without outcomes. I made the script wait for **every** outcome and for the 60-second Firehose buffer before comparing hashes, fixed the path, and re-ran it as rp2. The rp1 outcomes were checked separately in CloudWatch (6/6 `duplicate_skipped`).
> (Edit this to your own experience if a different AI output was the one you doubted most.)

---

## Questions to expect, with my answers

| Question | Answer (with where to point) |
|---|---|
| Which step makes the replay safe? | Decider step 5b: `event_id` + payload sha256 found in the idempotency table with `emitted=true` → return the stored decision, write nothing. **Not** SQS dedup: the replay used new dedup IDs on purpose. Same `event_id` with a different payload → MANUAL_REVIEW R-CONFLICT. |
| What happens to a refund in MANUAL_REVIEW? | The ticket goes to REVIEW and no money moves. The decider publishes a notification to SNS: masked PNR, no amounts. The topic's MANUAL_REVIEW subscription (a filter on the `decision` attribute) delivers it to the review inbox queue (`$INBOX`), where a person picks it up. The amount shows as `refund_awaiting_review` in settlement (query 13/14), and the open list is query 15. Gap: nothing records the person's decision back yet (backlog). |
| Where is the money DECIMAL? | `Decimal(row["fare_amount"])` in enrich → Parquet `decimal(12,2)`; the decider works in `Decimal`; the decision record holds a string; Athena uses `CAST(refund_amount AS DECIMAL(12,2))`. Never float, never summed across currencies. |
| Who can send to the queue? | Through the API: anyone with the API key (`x-api-key`), and API Gateway checks the event against the schema first. The API then sends with its own role `accelya-m8-vishal-api-sqs-role`, which allows only `sqs:SendMessage` on the refund-events queue ARN. Directly to SQS: only identities with `sqs:SendMessage` on that queue, which in the sandbox includes my own user (that's how replay sends). In production, replay would be its own scoped role, not a person. |
| What is the 3 a.m. alarm? | `accelya-m9-vishal-decider-errors`: the decider crashed or was throttled in 2 of the last 3 minutes (Errors + Throttles > 0). Its runbook line says to read the ERROR lines in the decider log group by `boundary`. Per-record failures don't count as Errors; they show as queue age and, after 5 receives, the DLQ alarm. Not a page: `inference-error-rate` needs over 50% no_model in 3 of 5 minutes, so one cold-start wave (my 2 of 5 scorings = 40%) doesn't wake anyone, and those refunds wait for a person in the review inbox. |
