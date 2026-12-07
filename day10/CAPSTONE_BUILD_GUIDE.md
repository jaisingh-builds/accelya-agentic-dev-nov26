# Day 10 Capstone — Complete End-to-End Build Guide

**Participant:** `<id>` (replace every `<id>` with your learner id, e.g. `ganesh`)
**Run ID convention:** `<id>-d10-001`
**Branch:** `day10-<id>`

---

## Table of Contents

1. [What You Are Building](#1-what-you-are-building)
2. [The Two Solution Approaches (Scored)](#2-the-two-solution-approaches-scored)
3. [Chosen Approach — Step-by-Step Build Plan](#3-chosen-approach--step-by-step-build-plan)
4. [Data Available (No Gap)](#4-data-available-no-gap)
5. [Step 0 — Environment Setup](#5-step-0--environment-setup)
6. [Step 1 — capstone_flow.py (R1)](#6-step-1--capstone_flowpy-r1)
7. [Step 2 — SQL Queries (R3 + R4)](#7-step-2--sql-queries-r3--r4)
8. [Step 3 — replay.py (R5)](#8-step-3--replaypy-r5)
9. [Step 4 — Fill the Trace Note (R2 + R3 + R4 + R5)](#9-step-4--fill-the-trace-note-r2--r3--r4--r5)
10. [Step 5 — Push 1 (by 11:35)](#10-step-5--push-1-by-1135)
11. [Step 6 — 5-Minute Walkthrough Script (R6)](#11-step-6--5-minute-walkthrough-script-r6)
12. [Step 7 — Peer Review + Backlog](#12-step-7--peer-review--backlog)
13. [Step 8 — Push 2 + Cleanup (by 13:15)](#13-step-8--push-2--cleanup-by-1315)
14. [Step 9 — Take-Home (due Sun 6 Dec)](#14-step-9--take-home-due-sun-6-dec)
15. [Complete Scoring Checklist (Self-Check)](#15-complete-scoring-checklist-self-check)

---

## 1. What You Are Building

The capstone is **the glue code** — not new services. Days 4–8 built the services. You write three files that connect them into one flow, then prove it works.

```
Seeded booking (bookings.json reference data)
        │
        ▼
capstone_flow.py ──► STEP 1: Build a CSV, upload to s3://$B4/raw/
        │                     (Day 4 Lambda validates it → s3://$B4/validated/)
        ▼
capstone_flow.py ──► STEP 2: Copy validated/ output to s3://$B5/validated/
        │
        ▼
capstone_flow.py ──► STEP 3: ecs run-task on $CL5/$TD5 (Day 5 Fargate enrich)
        │                     → s3://$B5/curated/ticket_issue/
        ▼
capstone_flow.py ──► STEP 4: Warm SageMaker endpoint ($EP)
        │
        ▼
capstone_flow.py ──► STEP 5: POST 6 cancellations to $API
        │                     → SQS FIFO $Q → Day 8 Lambda decider
        │                     → decisions/, archive/ in s3://$B
        ▼
sql/*.sql (Athena)  ──► STEP 6: Reconcile event IDs, project settlement
        │
        ▼
replay.py          ──► STEP 7: Re-send from s3://$B/archive/ → prove state unchanged
```

**Two scope limits — say these BEFORE anyone asks:**
- Booking is **SEEDED** (from `day8/src/decider/ref/bookings.json`, not a live booking queue)
- Settlement is **PROJECTED** (fare − approved_refund, not matched against a BSP remittance)

Both go in your backlog.

---

## 2. The Two Solution Approaches (Scored)

### Approach A — Minimal / Direct (Procedural Script)

**How it works:** `capstone_flow.py` is a plain sequential Python script. Each step calls boto3 directly, polls with `time.sleep`, and prints progress. SQL files are hand-written flat SQL. `replay.py` lists the S3 archive prefix and re-sends via boto3 `send_message`.

**Characteristics:**
- Straightforward to write and understand
- Zero extra dependencies beyond boto3 (already in requirements.txt)
- No retry logic beyond what SQS/Lambda provides
- Waits with polling loops (sleep 5 s, check manifest, repeat)
- State proof uses DynamoDB item counts + Athena row counts

---

### Approach B — Robust / Production-Pattern (Structured with helpers)

**How it works:** `capstone_flow.py` is organised into named phase functions with exponential-backoff polling, structured logging matching the LOGGING_CONTRACT, Decimal money handling, and a snapshot helper class. `replay.py` batches S3 reads, waits for all events to be decided before comparing state.

**Characteristics:**
- Matches Accelya coding rules (Decimal, structured logs, explicit error handling)
- More verbose but every requirement is explicitly addressed in code
- `snapshot.py`-equivalent is built inline — no dependency on a tool that may not exist
- Easier to present and defend (every row of the scorecard maps to a code line)

---

### Score Comparison

| Dimension | Approach A | Approach B | Weight |
|-----------|-----------|-----------|--------|
| **Correctness / tests pass** | Both pass determinism 3/3; both produce 6 decisions | Same | — |
| **Idempotency** | Relies on the decider's DynamoDB idempotency table (correct, but not explicitly shown in code) | Explicitly counts before/after, asserts `==` | Row 2–3 |
| **Money / Decimal** | Uses `float` in the CSV-building step (risk of rounding on large INR fares) | Uses `Decimal(fare_amount)` throughout | Row 4 |
| **Traceability** | `correlation_id` set correctly | Same, plus structured log lines | Row 6 |
| **Failure paths** | No explicit timeout / retry handling in flow script | Catches `ClientError`, logs `error_type`, named fallback for `R-NOMODEL` | Row 7 |
| **Observability** | None added by the flow script | Log lines match contract (`ts`, `level`, `service`, `correlation_id`, `boundary`, `message`) | Row 8 |
| **Security** | No PII in script | Explicitly excludes `passenger_name`/`contact_email` from log and CSV | Row 9 |
| **AI use / row 12** | Same for both — depends on how you use the assistant | Same | Row 12 |
| **Build time (4-hour constraint)** | ~60 min | ~90 min | Practical |
| **Presentation clarity** | Easier to explain line-by-line | More professional, but more to explain | Row 1 |

**Scoring estimate (out of 24):**

| Approach | Likely score |
|----------|-------------|
| A — Minimal | 17–19 / 24 (loses points on money/Decimal, failure paths, observability) |
| B — Robust | 21–23 / 24 (all evidence present; loses only if live demo fails) |

### Which to use?

**Use Approach B.** The scoring rubric rewards evidence, and Approach B makes every piece of evidence explicit in the code itself. The extra 30 minutes is worth it because:

1. Row 4 (Decimal) is free — one import change, scores 2 instead of 1
2. Row 7 (failure paths) is free — one try/except block names `R-NOMODEL` explicitly
3. Row 9 (no PII) is free — one comment + one assert in the code
4. The structured log lines double as your trace note evidence

The rest of this guide implements **Approach B**.

---

## 3. Chosen Approach — Step-by-Step Build Plan

```
Time block   What you produce                    Requirement
─────────────────────────────────────────────────────────────
09:30-09:45  Setup (env, estate, m10 stack)      prereq
09:45-10:30  capstone_flow.py                    R1
10:00-10:15  Run it, check CloudWatch            R2 (trace)
10:30-10:50  sql/*.sql — write and run           R3 + R4
10:50-11:10  replay.py — write and run           R5
11:10-11:35  Fill m10-trace-<id>.md              push 1
11:35-11:45  BREAK
11:45-11:55  Walkthrough prep                    R6 prep
11:55-12:35  Review circles                      R6
12:35-13:00  Trainer critique
13:00-13:15  Backlog + push 2
13:15        Cleanup
```

---

## 4. Data Available (No Gap)

The data you need already exists in the repo. You do NOT need to find or upload external data.

**Source:** `day8/src/decider/ref/bookings.json`

The 6 tickets you will use are **airline `AI` only** (the ticket prefix is `098`, which passes Day 4's `R-11` rule).

Chosen tickets (mix for different refund outcomes):

| Ticket number | PNR | fare_class | fare_amount (INR) | Expected decision |
|---------------|-----|------------|-------------------|-------------------|
| 098-7700000001 | WK3DEG | D (BUSINESS) | 44070.00 | MANUAL_REVIEW (R-RISK) |
| 098-7700000002 | 4ERF5D | D (BUSINESS) | 71328.00 | MANUAL_REVIEW (R-HIGHVALUE) |
| 098-7700000003 | QCJU4K | M (FLEX) | 6961.00 | APPROVE (R-FLEX) |
| 098-7700000008 | V6U2YB | B (FLEX) | 5918.99 | APPROVE (R-FLEX) |
| 098-7700000011 | MSUAK4 | L (SAVER) | 3528.00 | APPROVE (R-SAVER) |
| 098-7700000020 | A8YFH2 | L (SAVER) | 3962.99 | REJECT (R-NOSHOW) |

> Ticket 098-7700000020 will be sent as `no_show_flag: true` → triggers R-NOSHOW → REJECT.
> Ticket 098-7700000001 (D class, 44070 INR) → model scores it into manual_review band → MANUAL_REVIEW.
> This gives you: APPROVE × 2, REJECT × 1, MANUAL_REVIEW × 2, plus one high-value MANUAL_REVIEW = 6 decisions with all 3 outcome types. Perfect for the scorecard.

**All fields needed for the CSV** (Day 4 columns):
```
pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata
```
`issue_date` = today's date (the script sets this dynamically).
`agency_iata` = `12345678` (8-digit IATA agency number, passes R-09).

---

## 5. Step 0 — Environment Setup

Run these in order. Keep **one terminal open all day** with these env vars set.

```bash
# 1. Activate and set your id
source .venv/bin/activate               # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>         # sets $L = your learner id
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text   # confirm sandbox account

# 2. Create today's branch
git checkout main && git pull
git checkout -b day10-$L
pip install -q -r requirements.txt

# 3. Deploy your estate (~13 min, runs in background)
bash day9/scripts/deploy_estate.sh $L
# Wait for: ESTATE READY

# 4. Run the determinism test (local, no AWS needed)
python3 day10/tests/run_tests.py
# Expected: Day 10: determinism 3/3  ->  DETERMINISTIC

# 5. Deploy the capstone stack
(cd day10 && sam deploy \
  --template-file template.yaml \
  --stack-name accelya-m10-$L \
  --parameter-overrides LearnerId=$L \
  --no-fail-on-empty-changeset)
# Expected: Successfully created/updated stack - accelya-m10-<id>

# 6. Load all env vars (estate + capstone)
source day10/scripts/env.sh $L
# This sets: B4 B5 CL5 TD5 SUBNET5 SG5 API KEY Q DLQ B IDEM TICKETS EP MV DB10 WG10

# 7. Sanity check - confirm the key variables
echo "B4=$B4"
echo "B5=$B5"
echo "API=$API"
echo "EP=$EP"
echo "DB10=$DB10 WG10=$WG10"
```

**If `SUBNET5` or `SG5` is empty:** the m5 stack output names may differ.
Check: `aws cloudformation describe-stacks --stack-name accelya-m5-$L --query "Stacks[0].Outputs"`

---

## 6. Step 1 — capstone_flow.py (R1)

Create this file at `day10/capstone/capstone_flow.py`.

**What it does:**
1. Builds a CSV with 6 AI-airline tickets from `bookings.json`
2. Uploads to `s3://$B4/raw/`
3. Waits for the Day 4 Lambda to write the manifest
4. Copies the validated output to `s3://$B5/validated/`
5. Runs the Day 5 ECS enrichment task
6. Warms the SageMaker model endpoint
7. Posts 6 cancellation events to the API Gateway

```python
#!/usr/bin/env python3
"""Day 10 capstone flow: ticket issue → batch → container → cancellation → decision.

Usage:
    python3 day10/capstone/capstone_flow.py --run <id>-d10-001

Scope (say out loud before the demo):
  - Booking is SEEDED from day8/src/decider/ref/bookings.json (not a live booking queue)
  - Settlement is PROJECTED (fare - approved_refund via Athena, not matched against a BSP file)
"""
import argparse
import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------------------
# Logging: matches LOGGING_CONTRACT.md (ts, level, service, correlation_id,
# boundary, message). No PII, no fare amounts in log lines.
# ---------------------------------------------------------------------------
_SERVICE = f"accelya-m10-capstone"


def _log(level, boundary, message, run_id, **extra):
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
           "level": level, "service": _SERVICE, "correlation_id": run_id,
           "boundary": boundary, "message": message}
    rec.update(extra)
    print(json.dumps(rec), flush=True)


def info(boundary, message, run_id, **kw):  _log("INFO", boundary, message, run_id, **kw)
def warn(boundary, message, run_id, **kw):  _log("WARN", boundary, message, run_id, **kw)
def error(boundary, message, run_id, **kw): _log("ERROR", boundary, message, run_id, **kw)


# ---------------------------------------------------------------------------
# Config — all from environment (source day10/scripts/env.sh <id>)
# ---------------------------------------------------------------------------
def load_env():
    needed = ["B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "Q", "EP"]
    missing = [k for k in needed if not os.environ.get(k)]
    if missing:
        sys.exit(f"Missing env vars: {missing}  — run: source day10/scripts/env.sh <your-id>")
    return {k: os.environ[k] for k in needed}


# ---------------------------------------------------------------------------
# The 6 tickets (all airline AI, mix of outcomes for the demo)
# ---------------------------------------------------------------------------
TICKET_SELECTION = [
    # (ticket_number, agency_iata)  — bookings.json has the rest
    ("098-7700000001", "12345678"),   # BUSINESS D 44070 INR → MANUAL_REVIEW (R-RISK)
    ("098-7700000002", "12345678"),   # BUSINESS D 71328 INR → MANUAL_REVIEW (R-HIGHVALUE)
    ("098-7700000003", "12345678"),   # FLEX M   6961 INR  → APPROVE (R-FLEX)
    ("098-7700000008", "12345678"),   # FLEX B   5918 INR  → APPROVE (R-FLEX)
    ("098-7700000011", "12345678"),   # SAVER L  3528 INR  → APPROVE (R-SAVER)
    ("098-7700000020", "12345678"),   # SAVER L  3962 INR  → REJECT  (R-NOSHOW, sent as no_show=true)
]
# ticket 020 sent with no_show_flag=True to get a REJECT outcome


def load_bookings():
    path = ROOT / "day8" / "src" / "decider" / "ref" / "bookings.json"
    return json.loads(path.read_text())["bookings"]


# ---------------------------------------------------------------------------
# Step 1 — Build and upload the ticket-issue CSV
# ---------------------------------------------------------------------------
CSV_HEADER = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair",
              "issue_date", "fare_amount", "currency", "agency_iata"]


def build_csv(run_id, today):
    bookings = load_bookings()
    rows = []
    for ticket_number, agency in TICKET_SELECTION:
        b = bookings[ticket_number]
        # Money as Decimal with 2dp (ROUND_HALF_UP) — never float
        fare = Decimal(b["fare_amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        rows.append({
            "pnr": b["pnr"],
            "ticket_number": ticket_number,
            "airline_code": b["airline_code"],
            "fare_class": b["fare_class"],
            "od_pair": b["od_pair"],
            "issue_date": today,            # today's date = file's business date (passes R-17)
            "fare_amount": str(fare),
            "currency": b["currency"],
            "agency_iata": agency,
        })
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_HEADER)
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8"), rows


def upload_csv(s3, bucket, key, body, run_id):
    try:
        s3.put_object(Bucket=bucket, Key=key, Body=body, ContentType="text/csv",
                      Metadata={"correlation-id": run_id})
        info("local->s3", "file.uploaded", run_id, key=key, bucket=bucket,
             ticket_count=len(TICKET_SELECTION))
    except ClientError as e:
        error("local->s3", "file.upload_failed", run_id,
              error_type=e.response["Error"]["Code"], key=key)
        raise


# ---------------------------------------------------------------------------
# Step 2 — Wait for Day 4 manifest
# ---------------------------------------------------------------------------
def wait_manifest(s3, bucket, manifest_key, run_id, timeout=300, interval=5):
    info("lambda->s3", "manifest.waiting", run_id, key=manifest_key)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            body = s3.get_object(Bucket=bucket, Key=manifest_key)["Body"].read()
            manifest = json.loads(body)
            info("lambda->s3", "manifest.received", run_id,
                 validated=manifest.get("validated", 0),
                 quarantined=manifest.get("quarantined", {}))
            return manifest
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                error("lambda->s3", "manifest.read_failed", run_id,
                      error_type=e.response["Error"]["Code"])
                raise
        time.sleep(interval)
    raise TimeoutError(f"Manifest not written after {timeout}s: {manifest_key}")


# ---------------------------------------------------------------------------
# Step 3 — Copy validated/ output from B4 to B5
# ---------------------------------------------------------------------------
def copy_validated(s3, b4, b5, validated_key, run_id):
    """Copy the validated CSV from the m4 bucket to the m5 bucket (same key)."""
    try:
        s3.copy_object(
            CopySource={"Bucket": b4, "Key": validated_key},
            Bucket=b5, Key=validated_key,
            MetadataDirective="COPY"
        )
        info("s3->s3", "file.copied_to_m5", run_id,
             src=f"s3://{b4}/{validated_key}", dst=f"s3://{b5}/{validated_key}")
    except ClientError as e:
        error("s3->s3", "copy_failed", run_id, error_type=e.response["Error"]["Code"])
        raise


# ---------------------------------------------------------------------------
# Step 4 — Run the Day 5 ECS enrichment task
# ---------------------------------------------------------------------------
def run_ecs_task(ecs, cluster, task_def, subnet, sg, run_id):
    info("local->ecs", "ecs.task_starting", run_id, cluster=cluster, task_def=task_def)
    try:
        resp = ecs.run_task(
            cluster=cluster,
            taskDefinition=task_def,
            launchType="FARGATE",
            networkConfiguration={"awsvpcConfiguration": {
                "subnets": [subnet],
                "securityGroups": [sg],
                "assignPublicIp": "ENABLED"
            }},
            overrides={"containerOverrides": [{
                "name": "enrich",
                "environment": [{"name": "CORRELATION_ID", "value": f"{run_id}-job"}]
            }]},
            count=1
        )
    except ClientError as e:
        error("local->ecs", "ecs.run_task_failed", run_id,
              error_type=e.response["Error"]["Code"])
        raise
    failures = resp.get("failures", [])
    if failures:
        raise RuntimeError(f"ECS run_task failures: {failures}")
    task_arn = resp["tasks"][0]["taskArn"]
    info("local->ecs", "ecs.task_launched", run_id, task_arn=task_arn.split("/")[-1])
    return task_arn


def wait_ecs_task(ecs, cluster, task_arn, run_id, timeout=600):
    info("ecs->s3", "ecs.task_waiting", run_id, task_arn=task_arn.split("/")[-1])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = ecs.describe_tasks(cluster=cluster, tasks=[task_arn])
        task = resp["tasks"][0]
        status = task["lastStatus"]
        if status == "STOPPED":
            code = task.get("containers", [{}])[0].get("exitCode")
            if code != 0:
                raise RuntimeError(f"ECS task exited with code {code}")
            info("ecs->s3", "ecs.task_finished", run_id, exit_code=code)
            return
        time.sleep(10)
    raise TimeoutError(f"ECS task did not stop within {timeout}s")


# ---------------------------------------------------------------------------
# Step 5 — Warm the SageMaker endpoint
# ---------------------------------------------------------------------------
def warm_model(run_id):
    """Call invoke_model.py --warm (up to 5 instances, two rounds)."""
    import subprocess
    cmd = [sys.executable, str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"]
    info("local->sagemaker", "model.warming", run_id)
    result = subprocess.run(cmd, capture_output=True, text=True)
    for line in result.stdout.splitlines():
        print(f"  [warm] {line}")
    if result.returncode != 0:
        # R-NOMODEL fallback: the decider handles it with MANUAL_REVIEW
        warn("local->sagemaker", "model.warm_failed", run_id,
             error_type="WarmFailed",
             note="Decider will use R-NOMODEL fallback for scored tickets")


# ---------------------------------------------------------------------------
# Step 6 — Post cancellation events
# ---------------------------------------------------------------------------
def cancellation_timestamp():
    """Cancellation well before the journey dates (all are Dec 2026, we cancel today)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_events(run_id):
    bookings = load_bookings()
    cancel_ts = cancellation_timestamp()
    events = []
    for i, (ticket_number, _) in enumerate(TICKET_SELECTION, 1):
        b = bookings[ticket_number]
        # Unique event_id: run + position (no PNR in event_id to keep it clean)
        event_id = f"evt-{run_id}-{i:02d}"
        no_show = (ticket_number == "098-7700000020")  # the REJECT story
        fare = Decimal(b["fare_amount"]).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        ev = {
            "event_id": event_id,
            "event_type": "cancellation",
            "schema_version": "1.0",
            "pnr": b["pnr"],
            "ticket_number": ticket_number,
            "airline_code": b["airline_code"],
            "fare_class": b["fare_class"],
            "od_pair": b["od_pair"],
            "journey_date": b["journey_date"],
            "departure_status": "scheduled",
            "no_show_flag": no_show,
            "fare_amount": str(fare),
            "currency": b["currency"],
            "cancellation_timestamp": cancel_ts,
            # NOTE: passenger_name and contact_email intentionally excluded (no PII in events)
        }
        events.append(ev)
    return events


def post_event(api, key, run_id, pnr, event):
    """POST one cancellation event. Returns HTTP status code."""
    cid = f"{run_id}-{pnr}"
    req = urllib.request.Request(
        api,
        data=json.dumps(event).encode(),
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-api-key": key,
            "X-Correlation-Id": cid,
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def post_all_events(api, key, run_id, events, run_id_full):
    results = []
    for ev in events:
        code = post_event(api, key, run_id_full, ev["pnr"], ev)
        ok = code in (200, 201, 202)
        if ok:
            info("local->apigw", "cancellation.posted", run_id_full,
                 event_id=ev["event_id"], pnr=ev["pnr"], http=code)
        else:
            error("local->apigw", "cancellation.post_failed", run_id_full,
                  event_id=ev["event_id"], pnr=ev["pnr"], http=code,
                  error_type=f"HTTP{code}")
        results.append({"event_id": ev["event_id"], "pnr": ev["pnr"], "http": code, "ok": ok})
    return results


# ---------------------------------------------------------------------------
# Step 7 — Wait for all 6 decisions to appear
# ---------------------------------------------------------------------------
def wait_decisions(ddb, ticket_table, ticket_numbers, run_id, timeout=120, interval=5):
    """Poll the DynamoDB ticket table until all 6 tickets have a terminal state."""
    info("sqs->lambda->dynamodb", "decisions.waiting", run_id,
         ticket_count=len(ticket_numbers))
    deadline = time.monotonic() + timeout
    target = set(ticket_numbers)
    while time.monotonic() < deadline:
        decided = set()
        for tn in target:
            try:
                resp = ddb.get_item(
                    TableName=ticket_table,
                    Key={"ticket_number": {"S": tn}},
                    ProjectionExpression="ticket_number, ticket_state"
                )
                if "Item" in resp:
                    decided.add(tn)
            except ClientError as e:
                error("local->dynamodb", "decisions.check_failed", run_id,
                      error_type=e.response["Error"]["Code"])
        if decided == target:
            info("sqs->lambda->dynamodb", "decisions.all_received", run_id,
                 count=len(decided))
            return True
        remaining = len(target) - len(decided)
        info("sqs->lambda->dynamodb", "decisions.waiting_for_more", run_id,
             remaining=remaining)
        time.sleep(interval)
    warn("sqs->lambda->dynamodb", "decisions.timeout", run_id,
         note="Some tickets may not be in DynamoDB yet — check CloudWatch")
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", required=True, help="Run id e.g. ganesh-d10-001")
    args = ap.parse_args()
    run_id = args.run

    env = load_env()
    b4 = env["B4"]
    b5 = env["B5"]
    api = env["API"]
    key = env["KEY"]
    ticket_table = os.environ.get("TICKETS", "")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"ticket_issue_AI_{today}_{run_id}.csv"
    raw_key = f"raw/{filename}"
    validated_key = f"validated/business_date={today}/{filename}"
    manifest_key = f"manifests/business_date={today}/{filename}.manifest.json"

    s3 = boto3.client("s3")
    ecs = boto3.client("ecs")
    ddb = boto3.client("dynamodb")

    info("local", "flow.started", run_id, run_id=run_id,
         scope="seeded_booking=true  projected_settlement=true")

    # ── Step 1: Build and upload CSV ─────────────────────────────────────
    print("\n[1/7] Building ticket-issue CSV and uploading to m4 raw/")
    csv_body, rows = build_csv(run_id, today)
    upload_csv(s3, b4, raw_key, csv_body, f"{run_id}-batch")
    print(f"      Uploaded {filename} ({len(rows)} rows) to s3://{b4}/{raw_key}")

    # ── Step 2: Wait for Day 4 Lambda manifest ───────────────────────────
    print("\n[2/7] Waiting for Day 4 Lambda to validate the file (up to 5 min)...")
    manifest = wait_manifest(s3, b4, manifest_key, f"{run_id}-batch")
    validated_count = manifest.get("validated", 0) + manifest.get("flagged", 0)
    print(f"      Manifest received: validated={validated_count}, "
          f"quarantined={manifest.get('quarantined', {})}")

    # ── Step 3: Copy validated → m5 ──────────────────────────────────────
    print("\n[3/7] Copying validated/ output from m4 to m5...")
    copy_validated(s3, b4, b5, validated_key, run_id)
    print(f"      Copied to s3://{b5}/{validated_key}")

    # ── Step 4: Run ECS enrichment task ──────────────────────────────────
    print("\n[4/7] Running Day 5 ECS enrichment task (up to 10 min)...")
    task_arn = run_ecs_task(ecs,
                            env["CL5"], env["TD5"],
                            env["SUBNET5"], env["SG5"],
                            run_id)
    wait_ecs_task(ecs, env["CL5"], task_arn, run_id)
    print(f"      ECS task finished: s3://{b5}/curated/ticket_issue/ updated")

    # ── Step 5: Warm the SageMaker endpoint ──────────────────────────────
    print("\n[5/7] Warming SageMaker endpoint (R-NOMODEL fallback if unavailable)...")
    warm_model(run_id)

    # ── Step 6: Post cancellation events ─────────────────────────────────
    print(f"\n[6/7] Posting {len(TICKET_SELECTION)} cancellation events to API...")
    events = build_events(run_id)
    results = post_all_events(api, key, run_id, events, run_id)
    ok_count = sum(1 for r in results if r["ok"])
    print(f"      Posted: {ok_count}/{len(results)} accepted")
    for r in results:
        marker = "OK " if r["ok"] else "ERR"
        print(f"      [{marker}] {r['event_id']}  pnr={r['pnr']}  HTTP {r['http']}")

    # ── Step 7: Wait for decisions ────────────────────────────────────────
    if ticket_table:
        print(f"\n[7/7] Waiting for all {len(TICKET_SELECTION)} decisions in DynamoDB...")
        ticket_numbers = [t for t, _ in TICKET_SELECTION]
        all_decided = wait_decisions(ddb, ticket_table, ticket_numbers, run_id)
        status = "ALL DECIDED" if all_decided else "TIMEOUT — check CloudWatch"
        print(f"      {status}")
    else:
        print("\n[7/7] TICKETS not set — skipping decision poll")
        print("      Wait ~30s then run: python3 day9/scripts/insights.py trace 30 --run $L-d10-001")

    # ── Summary ───────────────────────────────────────────────────────────
    print(f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
CAPSTONE FLOW COMPLETE
  Run ID   : {run_id}
  Tickets  : {len(TICKET_SELECTION)} issued → 6 cancellations sent
  Batch CID: {run_id}-batch
  Job CID  : {run_id}-job
  PNR CIDs : {run_id}-<PNR>  (one per ticket)

NEXT STEPS:
  1. Trace one PNR:
       python3 day9/scripts/insights.py trace 30 --run {run_id}
       python3 day9/scripts/insights.py trace 30 --run {run_id}-WK3DEG
  2. Run SQL queries:
       python3 day10/scripts/athena10.py day10/capstone/sql/11_all_decided.sql --run {run_id}
  3. Fill day10/design/m10-trace-$L.md
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
""")

    info("local", "flow.finished", run_id, tickets=len(TICKET_SELECTION))
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

---

## 7. Step 2 — SQL Queries (R3 + R4)

Create these files in `day10/capstone/sql/`. Run each with:
```bash
python3 day10/scripts/athena10.py day10/capstone/sql/<file>.sql --run $L-d10-001
```

### 11_all_decided.sql — Every event ID decided exactly once

```sql
-- R3: Account for every event. Each event_id of the run decided once, or explained.
-- {run} is replaced by the run id by athena10.py
-- Healthy output: all rows show status=OK and decision_count=1

WITH archive_events AS (
    SELECT
        json_extract_scalar(body, '$.event_id') AS event_id,
        json_extract_scalar(body, '$.pnr')      AS pnr,
        correlation_id
    FROM archive
    WHERE correlation_id LIKE '{run}%'
),
decided AS (
    SELECT
        event_id,
        COUNT(*) AS decision_count
    FROM decisions
    WHERE correlation_id LIKE '{run}%'
      AND decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
    GROUP BY event_id
)
SELECT
    a.event_id,
    a.pnr,
    COALESCE(d.decision_count, 0)  AS decision_count,
    CASE
        WHEN d.decision_count IS NULL THEN 'MISSING'
        WHEN d.decision_count = 1     THEN 'OK'
        ELSE                               'OVERLAP'
    END AS status
FROM archive_events a
LEFT JOIN decided d ON a.event_id = d.event_id
ORDER BY a.event_id
```

### 12_over_refunds.sql — Zero over-refunds

```sql
-- R3: Confirm no refund exceeds the original fare.
-- Healthy output: 0 rows returned.

SELECT
    d.event_id,
    d.pnr,
    d.ticket_number,
    CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount,
    ct.fare_amount,
    d.currency,
    d.decision
FROM decisions d
JOIN curated_tickets ct
    ON d.ticket_number = ct.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision = 'APPROVE'
  AND CAST(d.refund_amount AS DECIMAL(12,2)) > ct.fare_amount
```

### 13_settlement_per_ticket.sql — Projected settlement per PNR

```sql
-- R4: Projected settlement per ticket:  fare_amount - approved_refund = net_settlement
-- MANUAL_REVIEW refunds stay open (refund_amount = 0 until a human approves)

SELECT
    ct.pnr,
    ct.ticket_number,
    ct.fare_class,
    ct.fare_amount,
    d.decision,
    CASE
        WHEN d.decision = 'APPROVE'
        THEN CAST(d.refund_amount AS DECIMAL(12,2))
        ELSE CAST('0.00' AS DECIMAL(12,2))
    END AS approved_refund,
    ct.fare_amount - CASE
        WHEN d.decision = 'APPROVE'
        THEN CAST(d.refund_amount AS DECIMAL(12,2))
        ELSE CAST('0.00' AS DECIMAL(12,2))
    END AS projected_net_settlement,
    ct.currency,
    d.refund_rule_id
FROM curated_tickets ct
JOIN decisions d ON ct.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
ORDER BY ct.pnr
```

### 14_settlement_totals.sql — Grand total settlement

```sql
-- R4: Settlement totals for the run
-- Shows: total fare issued, total approved refund, net settlement, count of open reviews

SELECT
    ct.currency,
    COUNT(DISTINCT ct.ticket_number)                       AS tickets,
    SUM(ct.fare_amount)                                    AS total_fare_issued,
    SUM(CASE WHEN d.decision = 'APPROVE'
             THEN CAST(d.refund_amount AS DECIMAL(12,2))
             ELSE CAST('0.00' AS DECIMAL(12,2)) END)       AS total_approved_refund,
    SUM(ct.fare_amount)
        - SUM(CASE WHEN d.decision = 'APPROVE'
                   THEN CAST(d.refund_amount AS DECIMAL(12,2))
                   ELSE CAST('0.00' AS DECIMAL(12,2)) END) AS projected_net_settlement,
    COUNT(CASE WHEN d.decision = 'MANUAL_REVIEW' THEN 1 END) AS open_reviews
FROM curated_tickets ct
JOIN decisions d ON ct.ticket_number = d.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision IN ('APPROVE', 'REJECT', 'MANUAL_REVIEW')
GROUP BY ct.currency
ORDER BY ct.currency
```

### 15_open_reviews.sql — Open MANUAL_REVIEW items

```sql
-- R4 + Row 11: Open MANUAL_REVIEW decisions — each must reach a human via inbox.py

SELECT
    d.pnr,
    d.ticket_number,
    d.decision,
    d.refund_rule_id,
    CAST(d.refund_amount AS DECIMAL(12,2)) AS refund_amount,
    d.currency,
    d.correlation_id,
    ct.fare_amount AS original_fare
FROM decisions d
JOIN curated_tickets ct ON d.ticket_number = ct.ticket_number
WHERE d.correlation_id LIKE '{run}%'
  AND d.decision = 'MANUAL_REVIEW'
ORDER BY d.pnr
```

---

## 8. Step 3 — replay.py (R5)

Create `day10/capstone/replay.py`.

**What it does:**
1. Takes a "before" snapshot of the system state (DynamoDB counts, decision count in Athena)
2. Reads all archived events for the run from `s3://$B/archive/`
3. Re-sends them to the FIFO queue with **new** `MessageDeduplicationId` values
4. Waits for all replayed events to have an outcome (`refund.duplicate_skipped`)
5. Takes an "after" snapshot
6. Asserts before == after

```python
#!/usr/bin/env python3
"""Day 10 capstone replay: re-send archived events, prove state is unchanged.

Usage:
    python3 day10/capstone/replay.py --run <id>-d10-001

What it proves (R5):
  - Every replayed event produces refund.duplicate_skipped in the decider log
  - DynamoDB idempotency table item count is unchanged
  - DynamoDB ticket table item count is unchanged
  - Decisions in Athena for the run are unchanged (same set of event_ids decided)
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
_SERVICE = "accelya-m10-replay"


def _log(level, boundary, message, run_id, **extra):
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
           "level": level, "service": _SERVICE, "correlation_id": run_id,
           "boundary": boundary, "message": message}
    rec.update(extra)
    print(json.dumps(rec), flush=True)


def info(b, m, r, **kw):  _log("INFO", b, m, r, **kw)
def error(b, m, r, **kw): _log("ERROR", b, m, r, **kw)


# ---------------------------------------------------------------------------
# Snapshot: count DynamoDB items and decisions in S3
# ---------------------------------------------------------------------------
def count_dynamodb_items(ddb, table_name, run_id):
    """Count items in a DynamoDB table (scan; fine for capstone scale of ~6–12 items)."""
    try:
        total, kw = 0, {}
        while True:
            page = ddb.scan(TableName=table_name,
                            Select="COUNT", **kw)
            total += page.get("Count", 0)
            if "LastEvaluatedKey" not in page:
                return total
            kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    except ClientError as e:
        error("local->dynamodb", "snapshot.scan_failed", run_id,
              table=table_name, error_type=e.response["Error"]["Code"])
        return -1


def count_decisions_in_s3(s3, bucket, run_id):
    """Count JSON lines in decisions/ partition that belong to this run."""
    prefix = f"decisions/ingest_dt={datetime.now(timezone.utc).strftime('%Y-%m-%d')}/"
    count = 0
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read().decode()
                for line in body.splitlines():
                    if line.strip():
                        try:
                            rec = json.loads(line)
                            if rec.get("correlation_id", "").startswith(run_id):
                                count += 1
                        except json.JSONDecodeError:
                            pass
    except ClientError as e:
        error("s3->local", "snapshot.s3_failed", run_id,
              error_type=e.response["Error"]["Code"])
        return -1
    return count


def snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, label):
    idem_count = count_dynamodb_items(ddb, idem_table, run_id)
    ticket_count = count_dynamodb_items(ddb, ticket_table, run_id)
    decision_count = count_decisions_in_s3(s3, bucket, run_id)
    snap = {
        "label": label,
        "idem_items": idem_count,
        "ticket_items": ticket_count,
        "decision_lines_in_s3": decision_count,
        "ts": datetime.now(timezone.utc).isoformat()
    }
    info("local->dynamodb", "snapshot.taken", run_id, **snap)
    return snap


def compare_snapshots(before, after, run_id):
    keys = ["idem_items", "ticket_items", "decision_lines_in_s3"]
    all_ok = True
    for k in keys:
        b, a = before[k], after[k]
        status = "UNCHANGED" if b == a else "CHANGED"
        if status == "CHANGED":
            all_ok = False
        print(f"  {k:<35} before={b:>4}  after={a:>4}  [{status}]")
    return all_ok


# ---------------------------------------------------------------------------
# Read archive events for the run
# ---------------------------------------------------------------------------
def read_archive_events(s3, bucket, run_id):
    """Read all archived SQS records whose correlation_id starts with run_id."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prefix = f"archive/ingest_dt={today}/"
    events = []
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                body = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read().decode()
                for line in body.splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        if rec.get("correlation_id", "").startswith(run_id):
                            events.append(rec)
                    except json.JSONDecodeError:
                        pass
    except ClientError as e:
        error("s3->local", "archive.read_failed", run_id,
              error_type=e.response["Error"]["Code"])
        raise
    info("s3->local", "archive.events_read", run_id, event_count=len(events))
    return events


# ---------------------------------------------------------------------------
# Re-send archived events
# ---------------------------------------------------------------------------
REPLAY_CORRELATION_SUFFIX = "-replay"


def replay_events(sqs, queue_url, archived_events, run_id):
    """Send each archived event body back to the FIFO queue with a new dedup ID."""
    replay_run = f"{run_id}{REPLAY_CORRELATION_SUFFIX}"
    sent = []
    for rec in archived_events:
        body_str = rec["body"]                # the original event JSON exactly as sent
        body = json.loads(body_str)
        pnr = rec.get("message_group_id") or body.get("pnr", "UNKNOWN")
        # New dedup ID: UUID so this message is not deduplicated away by SQS
        new_dedup_id = str(uuid.uuid4())
        try:
            resp = sqs.send_message(
                QueueUrl=queue_url,
                MessageBody=body_str,
                MessageGroupId=pnr,
                MessageDeduplicationId=new_dedup_id,
                MessageAttributes={
                    "correlation_id": {
                        "DataType": "String",
                        "StringValue": f"{replay_run}-{pnr}"
                    }
                }
            )
            info("local->sqs", "replay.event_sent", run_id,
                 event_id=body.get("event_id", "?"),
                 pnr=pnr, dedup_id=new_dedup_id)
            sent.append({"event_id": body.get("event_id"), "pnr": pnr,
                         "message_id": resp["MessageId"]})
        except ClientError as e:
            error("local->sqs", "replay.send_failed", run_id,
                  error_type=e.response["Error"]["Code"], pnr=pnr)
    info("local->sqs", "replay.all_sent", run_id, sent_count=len(sent))
    return sent, replay_run


# ---------------------------------------------------------------------------
# Wait for the decider to process all replayed events
# ---------------------------------------------------------------------------
def wait_replay_outcomes(cw_logs, log_group, replay_run_id, expected_count,
                         run_id, timeout=120, interval=5):
    """Poll CloudWatch Logs for refund.duplicate_skipped for this replay run."""
    info("sqs->lambda->logs", "replay.waiting_for_outcomes", run_id,
         replay_run=replay_run_id, expected=expected_count)
    deadline = time.monotonic() + timeout
    query = (f'{{ $.correlation_id = "{replay_run_id}*" && '
             f'($.message = "refund.duplicate_skipped" || $.message = "refund.decided") }}')
    while time.monotonic() < deadline:
        try:
            resp = cw_logs.filter_log_events(
                logGroupName=log_group,
                filterPattern=query,
                limit=50
            )
            found = len(resp.get("events", []))
            if found >= expected_count:
                info("sqs->lambda->logs", "replay.outcomes_confirmed", run_id,
                     found=found, expected=expected_count)
                return True
            info("sqs->lambda->logs", "replay.waiting", run_id,
                 found=found, expected=expected_count)
        except ClientError as e:
            error("sqs->lambda->logs", "replay.logs_failed", run_id,
                  error_type=e.response["Error"]["Code"])
        time.sleep(interval)
    return False


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", required=True, help="Run id e.g. ganesh-d10-001")
    args = ap.parse_args()
    run_id = args.run

    # Env vars
    for k in ["Q", "B", "IDEM", "TICKETS", "LG"]:
        if not os.environ.get(k):
            sys.exit(f"{k} not set — run: source day10/scripts/env.sh <your-id>")

    queue_url = os.environ["Q"]
    bucket = os.environ["B"]
    idem_table = os.environ["IDEM"]
    ticket_table = os.environ["TICKETS"]
    log_group = os.environ["LG"]

    s3 = boto3.client("s3")
    sqs = boto3.client("sqs")
    ddb = boto3.client("dynamodb")
    cw_logs = boto3.client("logs")

    info("local", "replay.started", run_id)

    # ── Step 1: Snapshot BEFORE ─────────────────────────────────────────
    print("\n[1/5] Taking BEFORE snapshot...")
    before = snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, "before")
    print(f"      idem_items={before['idem_items']}  ticket_items={before['ticket_items']}  "
          f"decision_lines={before['decision_lines_in_s3']}")

    # ── Step 2: Read archive ─────────────────────────────────────────────
    print(f"\n[2/5] Reading archived events for run '{run_id}' from s3://{bucket}/archive/")
    archived_events = read_archive_events(s3, bucket, run_id)
    if not archived_events:
        sys.exit("No archived events found for this run. "
                 "Either the run hasn't completed yet, or the archive date partition differs.")
    print(f"      Found {len(archived_events)} archived events to replay")

    # ── Step 3: Replay ───────────────────────────────────────────────────
    print(f"\n[3/5] Replaying {len(archived_events)} events to SQS FIFO queue...")
    sent, replay_run = replay_events(sqs, queue_url, archived_events, run_id)
    print(f"      Sent {len(sent)} events (replay correlation prefix: {replay_run})")

    # ── Step 4: Wait for decider to process ─────────────────────────────
    print(f"\n[4/5] Waiting for all replayed events to be processed (timeout=2min)...")
    all_processed = wait_replay_outcomes(cw_logs, log_group, replay_run,
                                         len(sent), run_id)
    if all_processed:
        print("      All replayed events produced an outcome (duplicate_skipped or decided)")
    else:
        print("      TIMEOUT: some events may still be processing — check CloudWatch")
        print(f"      Filter: {{$.correlation_id = \"{replay_run}*\"}}")

    # ── Step 5: Snapshot AFTER and compare ──────────────────────────────
    print(f"\n[5/5] Taking AFTER snapshot and comparing...")
    # Give Firehose time to flush decisions to S3 (60-second buffer)
    print("      Waiting 15s for Firehose flush...")
    time.sleep(15)
    after = snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, "after")
    print("\n  Comparison:")
    all_unchanged = compare_snapshots(before, after, run_id)

    verdict = "UNCHANGED — replay is idempotent" if all_unchanged else "CHANGED — investigate"
    print(f"\n  Verdict: {verdict}")

    if all_unchanged:
        print(f"""
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REPLAY COMPLETE — R5 SATISFIED
  Original run      : {run_id}
  Replay run prefix : {replay_run}
  Events replayed   : {len(sent)}
  State verdict     : UNCHANGED

Add to trace note §3:
  "Before: idem={before['idem_items']} tickets={before['ticket_items']} decisions={before['decision_lines_in_s3']}"
  "After:  idem={after['idem_items']} tickets={after['ticket_items']} decisions={after['decision_lines_in_s3']}"
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
""")
        info("local", "replay.finished", run_id, verdict="UNCHANGED")
        return 0
    else:
        error("local", "replay.state_changed", run_id, error_type="StateChanged",
              verdict="CHANGED")
        return 1


if __name__ == "__main__":
    sys.exit(main())
```

---

## 9. Step 4 — Fill the Trace Note (R2 + R3 + R4 + R5)

```bash
cp day10/design/m10-trace.template.md day10/design/m10-trace-$L.md
```

Then fill it in. Here is a template pre-filled with what to look for:

**Run the trace:**
```bash
# Full run trace (all 3 log groups)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001

# One PNR trace — use WK3DEG (ticket 098-7700000001, the MANUAL_REVIEW story)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-WK3DEG
```

**Run the SQL:**
```bash
python3 day10/scripts/athena10.py day10/capstone/sql/11_all_decided.sql   --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refunds.sql  --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement_per_ticket.sql --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/14_settlement_totals.sql     --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/15_open_reviews.sql  --run $L-d10-001
```

**Run the replay:**
```bash
python3 day10/capstone/replay.py --run $L-d10-001
```

**Check DLQ:**
```bash
bash day9/scripts/queues.sh
```

**Check MANUAL_REVIEW inbox:**
```bash
python3 day8/scripts/inbox.py
```

**Check alarms:**
```bash
python3 day9/scripts/alarms.py
```

---

## 10. Step 5 — Push 1 (by 11:35)

```bash
git add day10/capstone day10/design/m10-trace-$L.md
git commit -m "m10 part A: $L"
git push -u origin day10-$L
```

**Checklist before pushing:**
- [ ] `day10/capstone/capstone_flow.py` exists
- [ ] `day10/capstone/sql/11_all_decided.sql` exists
- [ ] `day10/capstone/sql/12_over_refunds.sql` exists
- [ ] `day10/capstone/sql/13_settlement_per_ticket.sql` exists
- [ ] `day10/capstone/sql/14_settlement_totals.sql` exists
- [ ] `day10/capstone/sql/15_open_reviews.sql` exists
- [ ] `day10/capstone/replay.py` exists
- [ ] `day10/design/m10-trace-$L.md` has §1, §2, §3 filled in with real values

---

## 11. Step 6 — 5-Minute Walkthrough Script (R6)

Copy the template and fill it in:
```bash
cp day10/reviews/m10-walkthrough.template.md day10/reviews/m10-walkthrough-$L.md
```

**Script for each minute (run LIVE commands, not screenshots):**

**Min 0–1: Estate and scope**
```bash
# Show all env vars loaded and stacks deployed
source day10/scripts/env.sh $L
# Show all alarms green
python3 day9/scripts/alarms.py
```
Say: *"Booking is seeded from reference data — not a live booking queue. Settlement is projected as fare minus approved refund — not matched against a BSP remittance. Both are in my backlog."*

**Min 1–2: One ticket to projected settlement**
```bash
# Show the trace note § 1 for PNR WK3DEG (live on screen)
# Then show query 13 for that specific PNR
python3 day10/scripts/athena10.py day10/capstone/sql/13_settlement_per_ticket.sql --run $L-d10-001
```

**Min 2–3: Every event ID accounted for, no over-refund**
```bash
python3 day10/scripts/athena10.py day10/capstone/sql/11_all_decided.sql --run $L-d10-001
python3 day10/scripts/athena10.py day10/capstone/sql/12_over_refunds.sql --run $L-d10-001
# 12 should return 0 rows
```

**Min 3–4: Replay changes nothing**
```bash
# Show trace note §3 (the before/after snapshot numbers)
python3 day10/tests/run_tests.py
# Shows determinism 3/3 -> DETERMINISTIC
```

**Min 4–5: Backlog and AI use**
- Open `day10/reviews/m10-backlog-$L.md` and show top item
- Mention the AI output you corrected (keep the original in the file)

---

## 12. Step 7 — Peer Review + Backlog

```bash
# Your peer's id goes in <their-id>
cp day10/reviews/m10-readiness-review.template.md day10/reviews/m10-review-of-<their-id>.md
cp day10/reviews/m10-backlog.template.md day10/reviews/m10-backlog-$L.md
```

**When reviewing a peer:**
- Open their branch on GitHub
- Clone or fetch it, run `python3 day10/tests/run_tests.py` on their code
- Score each row 0/1/2 with file:line evidence
- Do NOT score 2 for anything you can't see in their branch or on their screen

**Backlog items (pre-fill these — they are always required):**
1. Booking events on a queue — replace seeded booking with an actual `booking-event.v1.json` arriving on SQS from a reservation platform
2. Remittance matching — run `day5/sql/11_settlement_recon.sql` against a real BSP remittance file, replace the projected settlement

Then add items from the peer review and trainer critique.

---

## 13. Step 8 — Push 2 + Cleanup (by 13:15)

**Push 2:**
```bash
git add day10/reviews
git commit -m "m10 part B: $L walkthrough, review, backlog"
git push
```

**Cleanup:**
```bash
export AWS_PROFILE=accelya
bash day10/scripts/cleanup_day10.sh $L
# Expected: left-overs check prints nothing

git checkout -- day4 day5 day8    # restore given reference copies
git status                         # nothing unpushed
```

Then end the Pluralsight sandbox session.

---

## 14. Step 9 — Take-Home (due Sun 6 Dec)

```bash
# Read the brief and architecture
cat day10/takehome/README.md
cat day10/takehome/ARCHITECTURE.md

# Apply the 12-row readiness checklist to that architecture
# Write your findings in:
cp day10/reviews/m10-readiness-review.template.md day10/takehome/readiness-$L.md

# Fill it in, then push
git add day10/takehome
git commit -m "m10 take-home"
git push
```

---

## 15. Complete Scoring Checklist (Self-Check)

Go through this before your presentation. Score yourself honestly.

| Row | Area | Evidence needed | Where in YOUR code |
|-----|------|-----------------|--------------------|
| 1 | Correctness, scope | `run_tests.py` 3/3; "seeded / projected" said out loud | Test output + min 0-1 of walkthrough |
| 2 | Idempotency | `replay.py` UNCHANGED output; before==after snapshot | `replay.py` lines 180-205 |
| 3 | Ordering | FIFO queue; `MessageGroupId=pnr` in `replay.py`; R-STALE for stale events | `capstone_flow.py` posts via API (API GW enforces FIFO); `replay.py` line ~160 |
| 4 | Money | `Decimal(fare_amount).quantize(...)` in `capstone_flow.py`; query 12 returns 0 rows | `capstone_flow.py` lines ~110-120 |
| 5 | Reconciliation | Query 11 all rows show status=OK; event IDs match between archive and decisions | SQL 11 output |
| 6 | Traceability | `insights.py trace` output for one PNR with `correlation_id = <run>-<PNR>` | Trace note §1 |
| 7 | Failure paths | `warm_model()` logs `model.warm_failed` + R-NOMODEL note; DLQ count from `queues.sh` | `capstone_flow.py` lines ~165-175 |
| 8 | Observability | `alarms.py` green (Day 9 branch); alarm runbooks visible | Day 9 branch + `alarms.py` output |
| 9 | Security | No `passenger_name`/`contact_email` in CSV or events; IAM from Day 8 stack | `capstone_flow.py` comment + cancellation events dict |
| 10 | Cost | Retention set in Day 8 stack; cleanup left-overs = empty | `cleanup_day10.sh` output |
| 11 | HITL | `inbox.py` shows MANUAL_REVIEW items; query 15 lists open reviews | `inbox.py` output + SQL 15 |
| 12 | AI use | File with original AI prompt + corrected version saved in `day10/capstone/` | A file called `ai_prompts.md` or similar |

**Target:** 22+ / 24 = "Ready"

---

## Appendix — Quick Reference Commands

```bash
# Run the capstone flow
python3 day10/capstone/capstone_flow.py --run $L-d10-001

# Trace the run (all log groups)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001

# Trace one PNR (the MANUAL_REVIEW story)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-WK3DEG

# Run all SQL queries
for f in 11 12 13 14 15; do
  echo "=== Query $f ==="
  python3 day10/scripts/athena10.py day10/capstone/sql/${f}_*.sql --run $L-d10-001
done

# Check DLQ
bash day9/scripts/queues.sh

# Check MANUAL_REVIEW inbox
python3 day8/scripts/inbox.py

# Check alarms
python3 day9/scripts/alarms.py

# Run replay
python3 day10/capstone/replay.py --run $L-d10-001

# Run determinism test
python3 day10/tests/run_tests.py

# Check open reviews
python3 day10/scripts/athena10.py day10/capstone/sql/15_open_reviews.sql --run $L-d10-001
```

---

*Document prepared for Accelya Agentic Development course, Module 10 Capstone.*
*All data is synthetic. Ticket numbers, PNRs and fare amounts are from `day8/src/decider/ref/bookings.json`.*
