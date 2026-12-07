# M10 Walkthrough — ganesh

**Presenter:** ganesh
**Run ID:** ganesh-d10-001
**Date:** 2026-12-04
**Branch:** day10-ganesh

---

## Scope statement (say this FIRST, before minute 0)

> "Before I start: booking is **seeded** from reference data — not a live booking queue.
> Settlement is **projected** as fare minus approved refund — not matched against a BSP remittance file.
> Both are in my backlog as the next steps before production."

---

## Minute 0–1: Estate and scope

**Show on screen:**

```bash
source day10/scripts/env.sh ganesh
# Output confirms: B4= B5= CL5= API= EP= DB10= WG10= all set

python3 day9/scripts/alarms.py
# Shows all 7 alarms GREEN from Day 9 branch
```

**Say:** "My estate has 3 stacks: m4 (batch), m5 (container), m8 (events + model).
The m10 stack adds Athena tables over the archive. All alarms are green."

---

## Minute 1–2: One ticket to projected settlement

**Show on screen:**

```bash
# The PNR WK3DEG trace — ticket 098-7700000001
# fare_class D = BUSINESS → model scores it → MANUAL_REVIEW (R-RISK)
cat day10/capstone/artifacts/ganesh-d10-001/02_trace_pnr_WK3DEG.txt

# Then show its settlement row
python3 day10/scripts/athena10.py \
    day10/capstone/sql/13_settlement_pnr.sql --run ganesh-d10-001
```

**Say:** "Here is PNR WK3DEG traced from CloudWatch — 5 hops:
batch receive → validated write → ECS enrich → SageMaker score → decider decision.
The settlement row shows fare_issued = 44,070 INR, approved_refund = 0 (open review), net = 44,070 INR."

---

## Minute 2–3: Every event ID accounted for, zero over-refunds

**Show on screen:**

```bash
# SQL 11 — every event decided exactly once
python3 day10/scripts/athena10.py \
    day10/capstone/sql/11_all_decided.sql --run ganesh-d10-001
# All 6 rows: status=OK, decision_count=1

# SQL 12 — zero over-refunds
python3 day10/scripts/athena10.py \
    day10/capstone/sql/12_over_refunds.sql --run ganesh-d10-001
# 0 rows returned
```

**Say:** "Query 11 shows all 6 event IDs decided exactly once — no missing, no overlap.
Query 12 returns zero rows — no refund exceeds the original fare. R3 satisfied."

---

## Minute 3–4: Replay changes nothing

**Show on screen:**

```bash
# Show the replay verdict from the artifact file
cat day10/capstone/artifacts/ganesh-d10-001/MANIFEST.json

# Show the before/after table from replay.py output
# (Or run it live if time allows — takes ~30s)
python3 day10/capstone/replay.py --run ganesh-d10-001
```

**Expected output:**
```
  │  idem_items               │      6 │      6 │ UNCHANGED     │
  │  ticket_items             │      6 │      6 │ UNCHANGED     │
  │  decision_lines           │      6 │      6 │ UNCHANGED     │
  Verdict: UNCHANGED — R5 SATISFIED ✓
```

**Say:** "The replay re-sent all 6 archived events with new dedup IDs.
The decider logged `refund.duplicate_skipped` for each.
Before and after: 6 idempotency items, 6 ticket records, 6 decision lines. UNCHANGED."

---

## Minute 4–5: Backlog top item + AI rejected output

**Show on screen:**

```bash
cat day10/reviews/m10-backlog-ganesh.md
# Shows top item: booking events on a queue

cat day10/capstone/ai_prompts.md
# Shows the SQL query I rejected + why
```

**Say:** "My top backlog item is replacing the seeded booking with a live event on a queue.
For AI use — I kept every prompt. Here is a SQL query the AI generated that I rejected:
it used `json_extract()` instead of `json_extract_scalar()`, which returns a JSON type
Athena can't compare as a string, and it used `= '{run}'` instead of `LIKE '{run}%'`
so it would miss all PNR-scoped correlation IDs. I corrected both before running it."

---

## Evidence files

| Minute | Evidence file | Location |
|--------|--------------|----------|
| 0–1 | Alarms output | `day10/capstone/artifacts/ganesh-d10-001/08_alarms.txt` |
| 1–2 | PNR trace | `day10/capstone/artifacts/ganesh-d10-001/02_trace_pnr_WK3DEG.txt` |
| 1–2 | Settlement per PNR | `day10/capstone/artifacts/ganesh-d10-001/05_q13_settlement_pnr.txt` |
| 2–3 | All decided | `day10/capstone/artifacts/ganesh-d10-001/03_q11_all_decided.txt` |
| 2–3 | Over-refunds | `day10/capstone/artifacts/ganesh-d10-001/04_q12_over_refunds.txt` |
| 3–4 | Replay verdict | `day10/capstone/artifacts/ganesh-d10-001/MANIFEST.json` |
| 4–5 | Backlog | `day10/reviews/m10-backlog-ganesh.md` |
| 4–5 | AI rejected output | `day10/capstone/ai_prompts.md` |
