# Part B · Five-minute walkthrough preparation

Participant: `akhil` · Run shown: `akhil-d10-002` · Evidence date: 2026-12-09 UTC
PNR: `5W77ZV` · Ticket: `098-7700000005`

Prepared speaking notes, not a completed presentation or a peer/trainer assessment.
Verified evidence: `day10/design/m10-trace-akhil.md`. Part A commit: `e3c2a0f`.

## Before presenting

Use Git Bash from the repository root. Confirm that the active account is the intended current sandbox.
Do not show credentials, API key values, passenger fields or raw archived payloads on screen.

```bash
source .venv/Scripts/activate
export AWS_PROFILE=accelya
export AWS_DEFAULT_REGION=us-east-1
export MSYS_NO_PATHCONV=1
export PYTHONUTF8=1
aws sts get-caller-identity --query Account --output text
source day10/scripts/env.sh akhil
```

The account check is a deployment-target check, not evidence that the old estate still exists.
If the sandbox expired, say so: the trace note is recorded evidence, not a current live result.
Do not redeploy or create another business run during a five-minute presentation without planning it first.

The run occurred at 13:04–13:10 UTC on 2026-12-09. Choose a Logs Insights lookback that includes it:

```bash
LOOKBACK=$(python -c "from datetime import datetime, timezone; import math; print(max(60, math.ceil((datetime.now(timezone.utc)-datetime(2026,12,9,13,0,tzinfo=timezone.utc)).total_seconds()/60)+10))")
```

Pre-open the trace note, flow code, SQL folder and local `day10/runs/akhil-d10-002/replay.json`.
The local run files are git-ignored; they are not available merely by cloning the branch.
Pre-run read-only queries to check access and latency. Present actual output, not the expected values below as if live.
A broad time window cannot recover logs from an expired sandbox.

## Minute 0–1 · Estate and scope

**Say:**

> “My capstone connects three existing workloads. Module 4 validates a six-ticket issue CSV. Module 5 enriches it into
> curated Parquet using Fargate. Modules 6–8 process cancellations through a FIFO queue, apply refund rules and score
> eligible approvals with a SageMaker model. Module 10 uses Athena to reconcile the result and project settlement.
> Booking is seeded reference data; settlement is projected, not matched to remittance. This does not move money.”

**Show:** the env.sh output from setup, then:

```bash
python day9/scripts/alarms.py
```

**Point out:** endpoint `accelya-m8-akhil-refund-risk`, version `refund-risk-v1`.
Read the actual alarm states; do not claim seven healthy alarms. Day 10 does not deploy the m9 dashboard/four alarms.
The Day 9 branch holds the earlier observability work; its recorded model limitation is separate from this successful model deployment.

## Minute 1–2 · One ticket end to end

**Say:**

> “For ticket 098-7700000005, PNR 5W77ZV, the issue batch was received and validated at 13:04:40 UTC.
> Enrichment finished at 13:05:09. At 13:05:58 the cancellation was archived, model-scored and decided.
> The SAVER fare was INR 4,499.00. Its approved 75% refund was INR 3,374.25, leaving projected net INR 1,124.75.”

**Show:** the batch/job trace, then the narrower PNR trace:

```bash
python day9/scripts/insights.py trace "$LOOKBACK" --run akhil-d10-002
python day9/scripts/insights.py trace "$LOOKBACK" --run akhil-d10-002-5W77ZV
python day10/scripts/athena10.py day10/capstone/sql/13_projected_settlement.sql --run akhil-d10-002
```

**Point out:** `file.received`, `zone.written`, `job.finished`, `inference.scored`, `refund.decided`.
The batch/job trace is file-level, not per-ticket at every hop. The curated source_key and ticket join establish membership;
do not describe the PNR-only filter as including the batch/job lines.
If queries take too long, have their actual outputs ready in adjacent terminal tabs before starting.

## Minute 2–3 · Every event accounted for

**Say:**

> “I compare event IDs, not just totals. All six IDs reconcile. After replay each has two archived receipts but only
> one emitted decision. The over-refund query returns zero rows. Across six tickets, gross issued fare is
> INR 160,265.97, approved refunds are INR 103,426.23 and projected net is INR 56,839.74.
> One high-value ticket stays in manual review; its proposed refund is not deducted as approved.”

**Show:**

```bash
python day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run akhil-d10-002
python day10/scripts/athena10.py day10/capstone/sql/12_over_refund.sql --run akhil-d10-002
python day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql --run akhil-d10-002
```

**Point out:** six `OK` rows, `receipts=2`, `emissions=1`; zero over-refund rows; `awaiting_review=1`.
The SQL groups totals by currency and casts refund amounts to DECIMAL, never floating point.
The high-value review is `MSUAK4`, ticket `098-7700000012`, proposed INR 55,714.99.

## Minute 3–4 · Replay safety is not the same claim as determinism

**Say:**

> “I replayed the original bodies from S3, not regenerated events. New FIFO deduplication IDs ensured these were
> delivered again. Every event produced duplicate_skipped. Complete idempotency-table and ticket-table content hashes,
> plus decision-object keys and content hashes, were identical before and after. Raw archive receipts increased as
> expected. Separately, the local determinism tests prove repeatable decisions from fresh state.”

**Show:** replay log outcomes and the recorded before/after hashes in the trace note or local replay.json:

```bash
python day9/scripts/insights.py trace "$LOOKBACK" --run akhil-d10-002-replay-29d3a5f7
python day10/tests/run_tests.py
```

**Point out:** six `refund.duplicate_skipped` lines, 6 -> 6 rows in both tables, 1 -> 1 decision object, all hashes equal;
`determinism 3/3 -> DETERMINISTIC` if the current local reviewed code still passes.
The recorded replay completed at 13:09:34–13:09:35 UTC.

Do not rerun replay.py merely to display its old result: it sends another real replay, creates new logs/archive entries,
and takes several minutes. For an explicitly planned new demonstration, run it before the talk and use its new prefix.
Do not claim exactly-once delivery for all failures: an emit/mark crash can re-emit; consumers deduplicate decision_id.

## Minute 4–5 · Production gap and AI output challenged

**Say, if you agree with this proposed priority:**

> “Before production I would connect these projected refunds to a remittance-matching and exception-resolution process.
> Today the arithmetic is proven, but I cannot claim that cash settled. I would also replace seeded bookings with real
> booking events. These are acknowledged scope gaps, not completed features.”

**Then explain the actual AI correction:**

> “The first AI implementation selected six high-value fares. They validated, but every cancellation would have gone
> directly to review, so this would not prove model scoring. We stopped that trial before cancellations and changed
> selection to one high-value fare plus five lower fares. The final run has five inference.scored lines and one
> high-value review. Passing a file validator alone was not enough evidence of integration coverage.”

**Show:** the trial limitation and final trace in `m10-trace-akhil.md`, and the `high[:1] + low` selection in
`day10/capstone/capstone_flow.py`.

This is an assistant-proposed production priority, not a peer or trainer finding. Choose your own top item before speaking.
The backlog template remains unfilled until the actual review/critique. The original request to implement Labs 0–3 and
this conversation contain the AI prompt/output history; the trace note records the correction, not the complete transcript.

## Short answers to likely reviewer questions

| Question | Answer grounded in the implementation |
|---|---|
| Which step makes replay safe? | Event-id idempotency lookup plus a payload fingerprint; the atomic commit stores the decision and advances ticket state together. Same body/event ID is skipped; conflicting bodies are not silently accepted. FIFO deduplication alone is insufficient. |
| What happens to MANUAL_REVIEW? | The ticket is held in REVIEW and the SNS-filtered notification is routed to the review inbox. A person must resolve it; this capstone did not perform or prove human resolution. Its proposed amount is not an approved refund. |
| Where is money Decimal? | Refund arithmetic uses Python Decimal/ROUND_HALF_UP in the reviewed decider; SQL casts to DECIMAL(12,2); curated fare_amount is decimal(12,2). Show the relevant code/SQL, not a claim about floats. |
| Who can send to the queue? | The template grants the API Gateway integration role sqs:SendMessage on this queue. The sandbox caller also sent the authorized replay. This does not prove that only API Gateway can send; effective IAM permissions must be reviewed. |
| What wakes on-call at 3 a.m.? | A message reaching the refund DLQ is a concrete failure signal; queue age can warn earlier. Check current alarms and show the Day 9 branch for its runbooks. Do not invent a fresh DLQ incident for this run. |
| Did the model approve every cancellation? | No. Refund policy runs first. Five eligible decisions were model-scored; the high-value policy decision went directly to review. The model does not execute payments. |
| Why two archived receipts but one decision? | Archive-first intentionally captures the original and the replay. Idempotency prevents another refund decision emission for these duplicate deliveries. |
| Are counts alone enough to prove no change? | No. We compared complete table-row hashes and decision-object key/content hashes, waited for every replay outcome and allowed Firehose buffering time. This is evidence for this run, not a universal proof of all races. |

## Completion still belongs to the participant

- Rehearse to five minutes; pre-open query outputs to avoid spending the talk waiting.
- Confirm your production priority and use your own wording.
- Conduct the actual peer review and record genuine trainer feedback before completing the backlog.
- Do not mark the presentation/review complete based on this preparation file.
