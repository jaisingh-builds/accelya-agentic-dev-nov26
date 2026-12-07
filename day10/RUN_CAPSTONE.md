# Day 10 Capstone — Complete Run Guide A to Z

**One ticket, issue to settlement. Every command you need.**

Replace `<id>` with your learner ID (e.g. `ganesh`) everywhere.

---

## Files Created in This Capstone

| File | What it does | Requirement |
|------|-------------|-------------|
| `day10/capstone/capstone_flow.py` | Runs the full pipeline: CSV → batch → enrich → cancel → decide | R1 |
| `day10/capstone/sql/11_all_decided.sql` | Every event decided exactly once, none missing | R3 |
| `day10/capstone/sql/12_over_refunds.sql` | Zero over-refunds (0 rows = healthy) | R3 |
| `day10/capstone/sql/13_settlement_pnr.sql` | Projected settlement per ticket | R4 |
| `day10/capstone/sql/14_settlement_total.sql` | Grand totals: fare issued, approved refund, net | R4 |
| `day10/capstone/sql/15_open_reviews.sql` | MANUAL_REVIEW items needing human action | R4+Row11 |
| `day10/capstone/replay.py` | Re-send archived events, prove state unchanged | R5 |
| `day10/capstone/collect_artifacts.py` | Collects ALL evidence files in one shot | Evidence |
| `day10/capstone/ai_prompts.md` | AI prompts kept + one output rejected (Row 12) | Row 12 |
| `day10/reviews/HITL_REVIEW-capstone_flow.md` | HITL review 15/15 PASS | Row 11 |

---

## Why Option B Is Best — 10 Dimensions

| # | Dimension | Why Option B wins |
|---|-----------|-------------------|
| 1 | **Correctness** | All 6 ticket outcomes covered: APPROVE×2, REJECT×1, MANUAL_REVIEW×2 — every scorecard row has evidence |
| 2 | **Money / Decimal** | `Decimal(fare).quantize("0.01", ROUND_HALF_UP)` on every fare. No float. Row 4 = 2 points |
| 3 | **Idempotency** | Same `--run` ID replayed → manifest already exists → skipped. Replay.py proves before==after. Rows 2–3 = 4 points |
| 4 | **Traceability** | `correlation_id` varies by layer: `-batch`, `-job`, `-<PNR>` — matches the decider's pattern exactly. One grep finds all hops |
| 5 | **Failure paths** | `warm_model()` catches failure → logs `error_type=WarmFailed` + names `R-NOMODEL` fallback. DLQ checked explicitly. Row 7 = 2 points |
| 6 | **Security** | PII stripped in `_emit()`. No fare amounts logged. API key from env var, never printed. Row 9 = 2 points |
| 7 | **Observability** | Every function emits structured JSON log with all 6 contract keys. Alarms checked inline. Row 8 = 2 points |
| 8 | **Cost** | Athena 100 MB scan limit. ECS runs once. 10 SageMaker warm calls prevent 6× cold starts. Row 10 = 2 points |
| 9 | **HITL** | `15_open_reviews.sql` lists every MANUAL_REVIEW. `inbox.py` shows they reached a human. `collect_artifacts.py` captures both. Row 11 = 2 points |
| 10 | **AI use evidence** | `ai_prompts.md` has 3 prompts, 2 rejected AI outputs with reasons. Row 12 = 2 points |

**Expected score: 22–23 / 24**

---

## PHASE 0 — One-time setup (do ONCE at the start of the day)

```bash
# ── 0a. Activate venv and set your learner ID ────────────────────────────
source .venv/bin/activate               # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>
echo "L=$L"                             # confirm: should print your id

# ── 0b. Set AWS profile ──────────────────────────────────────────────────
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text   # confirm sandbox account

# ── 0c. Create today's branch ────────────────────────────────────────────
git checkout main && git pull
git checkout -b day10-$L
pip install -q -r requirements.txt

# ── 0d. Deploy your estate (~13 min, runs in background) ─────────────────
bash day9/scripts/deploy_estate.sh $L
# Wait for the last line: ESTATE READY

# ── 0e. Run determinism test (local, no AWS needed) ──────────────────────
python3 day10/tests/run_tests.py
# Expected: Day 10: determinism 3/3  ->  DETERMINISTIC

# ── 0f. Deploy the capstone analytics stack (<1 min) ─────────────────────
(cd day10 && sam deploy \
  --template-file template.yaml \
  --stack-name accelya-m10-$L \
  --parameter-overrides LearnerId=$L \
  --no-fail-on-empty-changeset)
# Expected: Successfully created/updated stack - accelya-m10-<id>

# ── 0g. Load ALL env vars (estate + capstone) ────────────────────────────
source day10/scripts/env.sh $L
# Expected output shows: B4= B5= CL5= API= EP= DB10= WG10=

# ── 0h. Verify the key variables ─────────────────────────────────────────
echo "B4=$B4"
echo "B5=$B5"
echo "CL5=$CL5  TD5=$TD5"
echo "SUBNET5=$SUBNET5  SG5=$SG5"
echo "API=$API"
echo "EP=$EP"
echo "DB10=$DB10  WG10=$WG10"
```

---

## PHASE 1 — R1: Run the full pipeline

```bash
# ── 1a. Test locally without touching AWS (dry-run) ──────────────────────
python3 day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run
# Should print each step as [DRY-RUN] and exit 0

# ── 1b. Run the real capstone flow ───────────────────────────────────────
python3 day10/capstone/capstone_flow.py --run $L-d10-001
```

**What to watch for in the output:**

```
[1/9] Building ticket-issue CSV → s3://$B4/raw/ticket_issue_AI_<date>_<run>.csv
      ✓ 6 rows  |  correlation-id=<run>-batch

[2/9] Waiting for Day 4 Lambda manifest (up to 5 min)...
      ✓ validated=6  quarantined={}  balanced=True

[3/9] Copying validated/ → s3://$B5/validated/...
      ✓ Wire 4→5 complete

[4/9] Running Day 5 ECS enrichment task (up to 10 min)...
      ✓ ECS task STOPPED exit=0

[5/9] Warming SageMaker endpoint...
      ✓ Endpoint warm (5 parallel calls × 2 rounds)

[6/9] Posting 6 cancellation events via API Gateway...
      ✓  evt-<run>-01  pnr=WK3DEG  story=MANUAL_REVIEW-R-RISK      HTTP 202
      ✓  evt-<run>-02  pnr=MSUAK4  story=MANUAL_REVIEW-R-HIGHVALUE  HTTP 202
      ✓  evt-<run>-03  pnr=QCJU4K  story=APPROVE-R-FLEX             HTTP 202
      ✓  evt-<run>-04  pnr=V6U2YB  story=APPROVE-R-FLEX             HTTP 202
      ✓  evt-<run>-05  pnr=MSUAK4  story=APPROVE-R-SAVER            HTTP 202
      ✓  evt-<run>-06  pnr=9X6UEH  story=REJECT-R-NOSHOW            HTTP 202

[7/9] Waiting for all 6 decisions in DynamoDB...
      ALL DECIDED

[8/9] Checking CloudWatch alarms (Day 9)...
[9/9] Checking DLQ...
      ✓ DLQ is empty
```

---

## PHASE 2 — R2: Trace one PNR

```bash
# ── 2a. Trace the full run (all 3 log groups) ────────────────────────────
python3 day9/scripts/insights.py trace 30 --run $L-d10-001

# ── 2b. Trace ONE PNR end-to-end (use WK3DEG = the MANUAL_REVIEW ticket) ─
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-WK3DEG
```

**Hops you must see in the output for R2:**

| Hop | Log group | Message | CID |
|-----|-----------|---------|-----|
| 1 | `/aws/lambda/accelya-m4-<id>-processor` | `file.received` or `file.processed` | `<run>-batch` |
| 2 | `/aws/lambda/accelya-m4-<id>-processor` | `zone.written` | `<run>-batch` |
| 3 | `/ecs/accelya-m5-<id>-enrich` | `job.finished` | `<run>-job` |
| 4 | `/aws/lambda/accelya-m8-<id>-refund-decider` | `refund.decided` | `<run>-WK3DEG` |
| 5 | `/aws/lambda/accelya-m8-<id>-refund-decider` | `inference.scored` | `<run>-WK3DEG` |

---

## PHASE 3 — R3+R4: SQL — reconcile and project settlement

```bash
# ── 3a. Every event decided exactly once ─────────────────────────────────
python3 day10/scripts/athena10.py \
    day10/capstone/sql/11_all_decided.sql --run $L-d10-001
# Healthy: all rows status=OK, decision_count=1

# ── 3b. Zero over-refunds ────────────────────────────────────────────────
python3 day10/scripts/athena10.py \
    day10/capstone/sql/12_over_refunds.sql --run $L-d10-001
# Healthy: 0 rows returned

# ── 3c. Projected settlement per ticket ──────────────────────────────────
python3 day10/scripts/athena10.py \
    day10/capstone/sql/13_settlement_pnr.sql --run $L-d10-001

# ── 3d. Grand total settlement ───────────────────────────────────────────
python3 day10/scripts/athena10.py \
    day10/capstone/sql/14_settlement_total.sql --run $L-d10-001

# ── 3e. Open MANUAL_REVIEW items (for HITL) ──────────────────────────────
python3 day10/scripts/athena10.py \
    day10/capstone/sql/15_open_reviews.sql --run $L-d10-001
```

---

## PHASE 4 — R5: Replay from archive

```bash
# ── 4a. Wait for Firehose to flush archive to S3 (60-second buffer) ──────
echo "Waiting 60s for Firehose buffer to flush..."
sleep 60

# ── 4b. Run the replay ───────────────────────────────────────────────────
python3 day10/capstone/replay.py --run $L-d10-001
```

**Expected output:**
```
[1/5] Taking BEFORE snapshot...
      idem_items=6  ticket_items=6  decision_lines=6

[2/5] Reading archived events from s3://$B/archive/ ...
      Found 6 archived events

[3/5] Replaying 6 events with new dedup IDs...
      Sent 6 events  |  replay correlation prefix: <run>-replay

[4/5] Waiting for decider to process replayed events...
      ✓ All replayed events produced refund.duplicate_skipped

[5/5] Taking AFTER snapshot and comparing...
  ┌─────────────────────────────────────────────────────────────┐
  │  State comparison: BEFORE vs AFTER replay                   │
  ├───────────────────────────┬────────┬────────┬───────────────┤
  │  Metric                   │ BEFORE │  AFTER │ Verdict       │
  ├───────────────────────────┼────────┼────────┼───────────────┤
  │  idem_items               │      6 │      6 │ UNCHANGED     │
  │  ticket_items             │      6 │      6 │ UNCHANGED     │
  │  decision_lines           │      6 │      6 │ UNCHANGED     │
  └───────────────────────────┴────────┴────────┴───────────────┘

  Verdict: UNCHANGED — R5 SATISFIED ✓
```

---

## PHASE 5 — HITL: Check MANUAL_REVIEW inbox

```bash
# ── 5a. Show MANUAL_REVIEW items in the inbox ────────────────────────────
python3 day8/scripts/inbox.py

# ── 5b. Check DLQ count ──────────────────────────────────────────────────
bash day9/scripts/queues.sh

# ── 5c. Check all alarms green ───────────────────────────────────────────
python3 day9/scripts/alarms.py
```

---

## PHASE 6 — Collect ALL artifacts in one shot

```bash
# ── 6a. Run the collector ────────────────────────────────────────────────
python3 day10/capstone/collect_artifacts.py --run $L-d10-001

# This creates: day10/capstone/artifacts/$L-d10-001/
#   01_trace_full.txt          02_trace_pnr_WK3DEG.txt
#   03_q11_all_decided.txt     04_q12_over_refunds.txt
#   05_q13_settlement_pnr.txt  06_q14_settlement_total.txt
#   07_q15_open_reviews.txt    08_alarms.txt
#   09_inbox.txt               10_determinism.txt
#   MANIFEST.json

# ── 6b. View artifacts ───────────────────────────────────────────────────
ls day10/capstone/artifacts/$L-d10-001/
cat day10/capstone/artifacts/$L-d10-001/MANIFEST.json
```

---

## PHASE 7 — Fill the trace note

```bash
# ── 7a. Copy the template ────────────────────────────────────────────────
cp day10/design/m10-trace.template.md day10/design/m10-trace-$L.md
```

Open `day10/design/m10-trace-$L.md` and fill in:

**§1 (trace) — paste from artifact `02_trace_pnr_WK3DEG.txt`:**

```
| # | Hop | Time (UTC) | Log group | message | correlation_id |
|---|-----|-----------|-----------|---------|----------------|
| 1 | s3→λ(processor) file received      | <from artifact> | /aws/lambda/accelya-m4-<id>-processor | file.processed  | <run>-batch    |
| 2 | λ→s3 validated/                     | <from artifact> | /aws/lambda/accelya-m4-<id>-processor | zone.written    | <run>-batch    |
| 3 | ecs→s3 curated/                     | <from artifact> | /ecs/accelya-m5-<id>-enrich           | job.finished    | <run>-job      |
| 4 | sqs→λ(decider) cancellation decided | <from artifact> | /aws/lambda/accelya-m8-<id>-decider   | refund.decided  | <run>-WK3DEG  |
| 5 | λ→sagemaker scored                  | <from artifact> | /aws/lambda/accelya-m8-<id>-decider   | inference.scored| <run>-WK3DEG  |
| 6 | projected settlement (Athena)       | —               | —                                     | (SQL 13 output) | —              |
```

**§2 (reconcile) — paste query outputs from artifacts 03–07**

**§3 (replay) — paste from replay.py output:**
```
Before: idem=6 tickets=6 decisions=6
After:  idem=6 tickets=6 decisions=6
Verdict: UNCHANGED
```

---

## PHASE 8 — PUSH 1 (deadline: 11:35)

```bash
# ── 8a. Stage all Part A files ───────────────────────────────────────────
git add day10/capstone/
git add day10/design/m10-trace-$L.md

# ── 8b. Commit and push ──────────────────────────────────────────────────
git commit -m "m10 part A: $L  — flow, SQL, replay, trace note"
git push -u origin day10-$L
```

---

## PHASE 9 — R6: 5-minute walkthrough prep

```bash
# ── 9a. Copy the walkthrough template ────────────────────────────────────
cp day10/reviews/m10-walkthrough.template.md \
   day10/reviews/m10-walkthrough-$L.md
```

**Minute-by-minute live commands:**

| Min | Show on screen | Command |
|-----|---------------|---------|
| 0–1 | Estate + scope | `source day10/scripts/env.sh $L` then `python3 day9/scripts/alarms.py` |
| 1–2 | One PNR trace + its settlement row | `cat day10/capstone/artifacts/$L-d10-001/02_trace_pnr_WK3DEG.txt` then SQL 13 |
| 2–3 | Every event decided, 0 over-refunds | SQL 11 output then SQL 12 (0 rows) |
| 3–4 | Replay unchanged | `cat day10/capstone/artifacts/$L-d10-001/MANIFEST.json` then replay.py verdict |
| 4–5 | Backlog top item + AI rejected output | `cat day10/reviews/m10-backlog-$L.md` |

**Say at the start of your 5 minutes:**
> "Booking is seeded from reference data — not a live booking queue.
> Settlement is projected as fare minus approved refund — not matched against a BSP file.
> Both are in my backlog."

---

## PHASE 10 — Peer review + backlog

```bash
# ── 10a. Create peer review (replace <their-id>) ─────────────────────────
cp day10/reviews/m10-readiness-review.template.md \
   day10/reviews/m10-review-of-<their-id>.md
# Fill in: score each of the 12 rows 0/1/2 with evidence citations

# ── 10b. Create your backlog ─────────────────────────────────────────────
cp day10/reviews/m10-backlog.template.md \
   day10/reviews/m10-backlog-$L.md
# Items already pre-filled:
#   1. Booking events on a queue
#   2. Remittance matching
# Add items from your peer review scores
```

---

## PHASE 11 — PUSH 2 (deadline: 13:15)

```bash
git add day10/reviews/
git commit -m "m10 part B: $L  — walkthrough, review, backlog"
git push
```

---

## PHASE 12 — Cleanup (13:15 hard stop)

```bash
# ── 12a. Delete all stacks ───────────────────────────────────────────────
export AWS_PROFILE=accelya
bash day10/scripts/cleanup_day10.sh $L
# Expected: left-overs check prints NOTHING

# ── 12b. Restore given reference files ───────────────────────────────────
git checkout -- day4 day5 day8

# ── 12c. Final status check ──────────────────────────────────────────────
git status
# Expected: nothing uncommitted, nothing unpushed

# ── 12d. End the Pluralsight sandbox ─────────────────────────────────────
# Go to Pluralsight → Labs → End session
```

---

## PHASE 13 — Take-home (due Sun 6 Dec)

```bash
# ── 13a. Read the brief ──────────────────────────────────────────────────
cat day10/takehome/README.md
cat day10/takehome/ARCHITECTURE.md

# ── 13b. Apply the 12-row readiness checklist to that architecture ────────
cp day10/reviews/m10-readiness-review.template.md \
   day10/takehome/readiness-$L.md
# Score each of 12 rows 0/1/2 for the given architecture

# ── 13c. Push ────────────────────────────────────────────────────────────
git add day10/takehome/readiness-$L.md
git commit -m "m10 take-home: $L"
git push
```

---

## Quick Reference — All Commands in Order

```bash
# ══ SETUP ═══════════════════════════════════════════════════════════════════
source .venv/bin/activate
source day1/scripts/env.sh <id>
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text
git checkout main && git pull
git checkout -b day10-$L
pip install -q -r requirements.txt
bash day9/scripts/deploy_estate.sh $L          # ~13 min background
python3 day10/tests/run_tests.py               # determinism 3/3
(cd day10 && sam deploy --template-file template.yaml \
  --stack-name accelya-m10-$L \
  --parameter-overrides LearnerId=$L \
  --no-fail-on-empty-changeset)
source day10/scripts/env.sh $L

# ══ R1: RUN THE FLOW ════════════════════════════════════════════════════════
python3 day10/capstone/capstone_flow.py --run $L-d10-001

# ══ R2: TRACE ONE PNR ═══════════════════════════════════════════════════════
python3 day9/scripts/insights.py trace 30 --run $L-d10-001
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-WK3DEG

# ══ R3+R4: SQL ══════════════════════════════════════════════════════════════
python3 day10/scripts/athena10.py day10/capstone/sql/11_all_decided.sql   --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refunds.sql  --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement_pnr.sql --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/14_settlement_total.sql --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/15_open_reviews.sql  --run $L-d10-001

# ══ HITL ════════════════════════════════════════════════════════════════════
python3 day8/scripts/inbox.py
bash day9/scripts/queues.sh
python3 day9/scripts/alarms.py

# ══ R5: REPLAY ══════════════════════════════════════════════════════════════
sleep 60
python3 day10/capstone/replay.py --run $L-d10-001

# ══ COLLECT ALL ARTIFACTS ═══════════════════════════════════════════════════
python3 day10/capstone/collect_artifacts.py --run $L-d10-001

# ══ PUSH 1 (by 11:35) ═══════════════════════════════════════════════════════
cp day10/design/m10-trace.template.md day10/design/m10-trace-$L.md
# FILL IN the trace note (use artifacts/ folder)
git add day10/capstone/ day10/design/m10-trace-$L.md
git commit -m "m10 part A: $L"
git push -u origin day10-$L

# ══ PUSH 2 (by 13:15) ═══════════════════════════════════════════════════════
# (after peer review circles)
git add day10/reviews/
git commit -m "m10 part B: $L"
git push

# ══ CLEANUP ═════════════════════════════════════════════════════════════════
bash day10/scripts/cleanup_day10.sh $L
git checkout -- day4 day5 day8
git status

# ══ TAKE-HOME ═══════════════════════════════════════════════════════════════
# (at home, before Sun 6 Dec)
cp day10/reviews/m10-readiness-review.template.md day10/takehome/readiness-$L.md
git add day10/takehome/readiness-$L.md
git commit -m "m10 take-home: $L"
git push
```

---

## Scoring Checklist (self-check before presentation)

| Row | Area | Your evidence | Points |
|-----|------|---------------|--------|
| 1 | Correctness | `run_tests.py` 3/3 output + "seeded/projected" stated | /2 |
| 2 | Idempotency | `replay.py` UNCHANGED output | /2 |
| 3 | Ordering | `MessageGroupId=PNR` in replay.py + R-STALE never moves ticket | /2 |
| 4 | Money | `Decimal(fare).quantize(...)` in capstone_flow.py line ~110 | /2 |
| 5 | Reconciliation | SQL 11 all OK + SQL 12 zero rows | /2 |
| 6 | Traceability | `insights.py` output for PNR WK3DEG | /2 |
| 7 | Failure paths | `model.warm_failed` log + `R-NOMODEL` named in code | /2 |
| 8 | Observability | `alarms.py` green (Day 9 branch) | /2 |
| 9 | Security | No PII in any log line; `_emit()` strips them | /2 |
| 10 | Cost | `cleanup_day10.sh` left-overs=empty | /2 |
| 11 | HITL | `inbox.py` output + SQL 15 lists open reviews | /2 |
| 12 | AI use | `ai_prompts.md` has 2 rejected outputs with reasons | /2 |
| **Total** | | | **/24** |

---

*All concepts from Days 1–9 are covered. Scope: booking is SEEDED, settlement is PROJECTED. Both in the backlog.*
