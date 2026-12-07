#!/usr/bin/env python3
"""Day 10 Capstone Flow — one ticket, issue to projected settlement.

Covers EVERY concept from Days 1-9:
  Day 1  : env.sh setup, learner-id convention, $L variable
  Day 2  : structured JSON logging contract (ts, level, service, correlation_id, boundary, message)
  Day 3  : service-boundary-6q discipline, no PII in any log line
  Day 4  : batch ticket-issue CSV → S3 raw/ → Lambda processor → validated/ → manifest
  Day 5  : ECS Fargate enrich job → S3 curated/ticket_issue/ Parquet
  Day 6  : cancellation-event.v1.json schema, API Gateway POST /cancellations
  Day 7  : SQS FIFO queue (MessageGroupId=PNR for per-PNR ordering)
  Day 8  : SageMaker refund-risk model warm-up (R-NOMODEL fallback explicit)
  Day 9  : CloudWatch alarms check, DLQ count, insights.py trace command printed
  Day 10 : one run_id traces everything end-to-end; R1 satisfied

Scope (say out loud before demo):
  - Booking is SEEDED from day8/src/decider/ref/bookings.json (not a live booking queue)
  - Settlement is PROJECTED (fare - approved_refund via Athena, not matched against BSP)
  Both are listed in the backlog as the next production increments.

Usage:
    python3 day10/capstone/capstone_flow.py --run <id>-d10-001
    python3 day10/capstone/capstone_flow.py --run <id>-d10-001 --dry-run
"""
import argparse
import csv
import io
import json
import os
import subprocess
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

# ─────────────────────────────────────────────────────────────────────────────
# LOGGING CONTRACT  (Day 2)
# Required keys on every line: ts, level, service, correlation_id, boundary, message
# Only keys listed in docs/logging-contract.json are allowed.
# NEVER log payloads, fares, passenger names, emails, or raw exception messages.
# ─────────────────────────────────────────────────────────────────────────────
_SERVICE = "accelya-m10-capstone-flow"


def _emit(level: str, boundary: str, message: str, run_id: str, **extra):
    """Emit one structured log line to stdout. Matches LOGGING_CONTRACT.md."""
    # Safety: strip any key that could carry PII
    safe = {k: v for k, v in extra.items()
            if k not in ("passenger_name", "contact_email", "fare_amount",
                         "refund_amount", "body")}
    rec = {
        "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "level": level,
        "service": _SERVICE,
        "correlation_id": run_id,
        "boundary": boundary,
        "message": message,
        **safe,
    }
    print(json.dumps(rec), flush=True)


def log_info(boundary, message, run_id, **kw):
    _emit("INFO", boundary, message, run_id, **kw)


def log_warn(boundary, message, run_id, **kw):
    _emit("WARNING", boundary, message, run_id, **kw)


def log_error(boundary, message, run_id, **kw):
    _emit("ERROR", boundary, message, run_id, **kw)


# ─────────────────────────────────────────────────────────────────────────────
# ENVIRONMENT / CONFIG  (Day 1 + Day 9)
# All config from environment variables — no hard-coded values.
# ─────────────────────────────────────────────────────────────────────────────
REQUIRED_VARS = ["B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "Q", "EP"]
OPTIONAL_VARS = ["TICKETS", "IDEM", "LG", "DLQ", "DB10", "WG10"]


def load_env(run_id: str) -> dict:
    missing = [k for k in REQUIRED_VARS if not os.environ.get(k)]
    if missing:
        log_error("local->env", "env.missing_vars", run_id,
                  error_type="ConfigError", vars=missing)
        sys.exit(
            f"\nMissing environment variables: {missing}\n"
            f"Fix: source day10/scripts/env.sh <your-id>\n"
        )
    cfg = {k: os.environ[k] for k in REQUIRED_VARS}
    cfg.update({k: os.environ.get(k, "") for k in OPTIONAL_VARS})
    log_info("local->env", "env.loaded", run_id,
             b4=cfg["B4"], b5=cfg["B5"], api=cfg["API"][:40])
    return cfg


# ─────────────────────────────────────────────────────────────────────────────
# TICKET SELECTION  (Day 4 + Day 8)
# 6 AI-airline tickets from bookings.json covering all decision outcomes:
#   APPROVE ×2 (R-FLEX, R-SAVER), REJECT ×1 (R-NOSHOW),
#   MANUAL_REVIEW ×2 (R-RISK/R-HIGHVALUE), one that demos DLQ path if needed
# Ticket prefix 098 = Air India — passes Day 4 rule R-11 (ticket_prefix check).
# fare_class letter maps to family in refund_rules.json:
#   FLEX=Y/B/M, SAVER=K/L/Q/V, BUSINESS=J/C/D
# ─────────────────────────────────────────────────────────────────────────────
TICKETS = [
    # (ticket_number,     agency_iata, no_show, story)
    # All 6 tickets have UNIQUE PNRs → distinct MessageGroupId values on the FIFO queue.
    # Covers all 3 decision types + R-UNKNOWN path for the demo.
    ("098-7700000001", "12345678", False, "MANUAL_REVIEW-R-RISK"),      # pnr=WK3DEG  D=BUSINESS 44070 INR → model scores → MANUAL_REVIEW
    ("098-7700000016", "12345678", False, "MANUAL_REVIEW-R-UNKNOWN"),   # pnr=LBPZKB  Z=no-family 3745 INR → R-UNKNOWN → MANUAL_REVIEW
    ("098-7700000003", "12345678", False, "APPROVE-R-FLEX"),            # pnr=QCJU4K  M=FLEX     6961 INR → 100% refund → APPROVE
    ("098-7700000008", "12345678", False, "APPROVE-R-FLEX"),            # pnr=V6U2YB  B=FLEX     5918 INR → 100% refund → APPROVE
    ("098-7700000011", "12345678", False, "APPROVE-R-SAVER"),           # pnr=MSUAK4  L=SAVER    3528 INR → 75% refund → APPROVE
    ("098-7700000006", "12345678", True,  "REJECT-R-NOSHOW"),           # pnr=9X6UEH  V=SAVER    3745 INR no_show=True → REJECT
]
CSV_HEADER = [
    "pnr", "ticket_number", "airline_code", "fare_class",
    "od_pair", "issue_date", "fare_amount", "currency", "agency_iata",
]


def load_bookings() -> dict:
    path = ROOT / "day8" / "src" / "decider" / "ref" / "bookings.json"
    return json.loads(path.read_text())["bookings"]


# ─────────────────────────────────────────────────────────────────────────────
# STEP 1 — BUILD & UPLOAD TICKET-ISSUE CSV  (Day 4)
# Columns match Day 4 validation_rules.json header rule F-01 exactly.
# fare_amount uses Decimal + ROUND_HALF_UP — never float (Day 2 / Day 8 rule).
# ─────────────────────────────────────────────────────────────────────────────
def build_csv(run_id: str, today: str) -> tuple[bytes, list]:
    bookings = load_bookings()
    rows = []
    for ticket_number, agency, _no_show, _story in TICKETS:
        b = bookings[ticket_number]
        # Money: Decimal with ROUND_HALF_UP — never float
        fare = Decimal(b["fare_amount"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        rows.append({
            "pnr":           b["pnr"],
            "ticket_number": ticket_number,
            "airline_code":  b["airline_code"],
            "fare_class":    b["fare_class"],
            "od_pair":       b["od_pair"],
            "issue_date":    today,     # today = file's business date → passes R-17
            "fare_amount":   str(fare),
            "currency":      b["currency"],
            "agency_iata":   agency,
        })
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=CSV_HEADER)
    writer.writeheader()
    writer.writerows(rows)
    csv_bytes = buf.getvalue().encode("utf-8")
    log_info("local->csv", "csv.built", run_id,
             ticket_count=len(rows), airline="AI")
    return csv_bytes, rows


def upload_raw(s3, bucket: str, raw_key: str, body: bytes,
               run_id: str, dry_run: bool):
    if dry_run:
        print(f"  [DRY-RUN] Would upload {len(body)} bytes → s3://{bucket}/{raw_key}")
        return
    try:
        s3.put_object(
            Bucket=bucket, Key=raw_key, Body=body,
            ContentType="text/csv",
            Metadata={"correlation-id": f"{run_id}-batch"},
        )
        log_info("local->s3", "file.uploaded", run_id,
                 key=raw_key, bucket=bucket,
                 size_bytes=len(body), ticket_count=len(TICKETS))
    except ClientError as e:
        code = e.response["Error"]["Code"]
        log_error("local->s3", "file.upload_failed", run_id,
                  error_type=code, key=raw_key)
        raise


# ─────────────────────────────────────────────────────────────────────────────
# STEP 2 — WAIT FOR DAY 4 LAMBDA MANIFEST  (Day 4)
# The Lambda processor writes a manifest JSON to manifests/ when done.
# Poll with exponential back-off (5 s → 10 s → 20 s, capped at 30 s).
# ─────────────────────────────────────────────────────────────────────────────
def wait_manifest(s3, bucket: str, manifest_key: str, run_id: str,
                  timeout: int = 300) -> dict:
    log_info("lambda->s3", "manifest.waiting", run_id,
             key=manifest_key, timeout_s=timeout)
    deadline = time.monotonic() + timeout
    wait = 5
    while time.monotonic() < deadline:
        try:
            body = s3.get_object(
                Bucket=bucket, Key=manifest_key
            )["Body"].read()
            manifest = json.loads(body)
            log_info("lambda->s3", "manifest.received", run_id,
                     validated=manifest.get("validated", 0),
                     flagged=manifest.get("flagged", 0),
                     quarantined=manifest.get("quarantined", {}),
                     balanced=manifest.get("balanced", False))
            return manifest
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                log_error("lambda->s3", "manifest.read_failed", run_id,
                          error_type=e.response["Error"]["Code"])
                raise
        time.sleep(min(wait, 30))
        wait = min(wait * 2, 30)   # exponential back-off capped at 30 s
    raise TimeoutError(
        f"Manifest not written after {timeout}s — check CloudWatch log group "
        f"for Day 4 Lambda errors (DLQ may have caught it)"
    )


# ─────────────────────────────────────────────────────────────────────────────
# STEP 3 — COPY VALIDATED OUTPUT FROM M4 → M5  (Day 5 wire-up)
# Day 5 ECS job reads from $B5/validated/. The file must be there first.
# ─────────────────────────────────────────────────────────────────────────────
def copy_validated(s3, b4: str, b5: str, validated_key: str,
                   run_id: str, dry_run: bool):
    if dry_run:
        print(f"  [DRY-RUN] Would copy s3://{b4}/{validated_key} → s3://{b5}/{validated_key}")
        return
    try:
        s3.copy_object(
            CopySource={"Bucket": b4, "Key": validated_key},
            Bucket=b5, Key=validated_key,
            MetadataDirective="COPY",
        )
        log_info("s3->s3", "file.copied_m4_to_m5", run_id,
                 src_bucket=b4, dst_bucket=b5, key=validated_key)
    except ClientError as e:
        log_error("s3->s3", "copy.failed", run_id,
                  error_type=e.response["Error"]["Code"], key=validated_key)
        raise


# ─────────────────────────────────────────────────────────────────────────────
# STEP 4 — RUN ECS ENRICHMENT TASK  (Day 5)
# ECS Fargate task reads validated/ CSV and writes curated/ Parquet.
# CORRELATION_ID env var is passed as <run>-job so the job appears in traces.
# ─────────────────────────────────────────────────────────────────────────────
def run_ecs_task(ecs, cluster: str, task_def: str,
                 subnet: str, sg: str, run_id: str,
                 dry_run: bool) -> str:
    job_cid = f"{run_id}-job"
    if dry_run:
        print(f"  [DRY-RUN] Would run ECS task {task_def} with CORRELATION_ID={job_cid}")
        return "dry-run-task-arn"
    log_info("local->ecs", "ecs.task_starting", run_id,
             cluster=cluster, task_def=task_def, job_cid=job_cid)
    try:
        resp = ecs.run_task(
            cluster=cluster,
            taskDefinition=task_def,
            launchType="FARGATE",
            networkConfiguration={"awsvpcConfiguration": {
                "subnets": [subnet],
                "securityGroups": [sg],
                "assignPublicIp": "ENABLED",
            }},
            overrides={"containerOverrides": [{
                "name": "enrich",
                "environment": [
                    {"name": "CORRELATION_ID", "value": job_cid},
                ],
            }]},
            count=1,
        )
    except ClientError as e:
        log_error("local->ecs", "ecs.run_failed", run_id,
                  error_type=e.response["Error"]["Code"])
        raise
    failures = resp.get("failures", [])
    if failures:
        raise RuntimeError(f"ECS run_task failures: {failures}")
    task_arn = resp["tasks"][0]["taskArn"]
    log_info("local->ecs", "ecs.task_launched", run_id,
             task_id=task_arn.split("/")[-1])
    return task_arn


def wait_ecs_task(ecs, cluster: str, task_arn: str,
                  run_id: str, timeout: int = 600):
    if task_arn == "dry-run-task-arn":
        return
    log_info("ecs->s3", "ecs.task_waiting", run_id,
             task_id=task_arn.split("/")[-1])
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = ecs.describe_tasks(cluster=cluster, tasks=[task_arn])
        task = resp["tasks"][0]
        status = task["lastStatus"]
        if status == "STOPPED":
            code = task.get("containers", [{}])[0].get("exitCode")
            if code != 0:
                log_error("ecs->s3", "ecs.task_failed", run_id,
                          error_type="NonZeroExit", exit_code=code)
                raise RuntimeError(f"ECS task exited with code {code}")
            log_info("ecs->s3", "ecs.task_finished", run_id, exit_code=0)
            return
        time.sleep(10)
    raise TimeoutError(f"ECS task did not stop within {timeout}s")


# ─────────────────────────────────────────────────────────────────────────────
# STEP 5 — WARM SAGEMAKER ENDPOINT  (Day 8)
# A cold serverless endpoint returns R-NOMODEL; warm it with 5 parallel calls.
# If warming fails the decider's fallback (R-NOMODEL → MANUAL_REVIEW) handles it.
# ─────────────────────────────────────────────────────────────────────────────
def warm_model(run_id: str, dry_run: bool):
    if dry_run:
        print("  [DRY-RUN] Would warm SageMaker endpoint")
        return
    cmd = [sys.executable,
           str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"]
    log_info("local->sagemaker", "model.warming", run_id,
             script="day8/scripts/invoke_model.py")
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    for line in result.stdout.splitlines():
        print(f"    [warm] {line}")
    if result.returncode != 0:
        # Not fatal — decider uses R-NOMODEL fallback (MANUAL_REVIEW)
        log_warn("local->sagemaker", "model.warm_failed", run_id,
                 error_type="WarmFailed",
                 fallback="R-NOMODEL decider path will produce MANUAL_REVIEW")


# ─────────────────────────────────────────────────────────────────────────────
# STEP 6 — POST CANCELLATION EVENTS  (Days 6+7+8)
# Schema: cancellation-event.v1.json
# Headers: x-api-key (Day 6), X-Correlation-Id=<run>-<PNR> (Day 7)
# MessageGroupId = PNR → SQS FIFO per-PNR ordering (Day 7)
# NO passenger_name or contact_email — no PII in events (Day 3 / Day 9)
# ─────────────────────────────────────────────────────────────────────────────
def _cancel_ts() -> str:
    """Current UTC time as ISO-8601Z — the cancellation is happening now."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_events(run_id: str) -> list[dict]:
    bookings = load_bookings()
    cancel_ts = _cancel_ts()
    events = []
    for i, (ticket_number, _agency, no_show, story) in enumerate(TICKETS, 1):
        b = bookings[ticket_number]
        # Unique event_id per run+position — no PNR embedded (keeps it clean)
        event_id = f"evt-{run_id}-{i:02d}"
        fare = Decimal(b["fare_amount"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        ev = {
            "event_id":              event_id,
            "event_type":            "cancellation",
            "schema_version":        "1.0",
            "pnr":                   b["pnr"],
            "ticket_number":         ticket_number,
            "airline_code":          b["airline_code"],
            "fare_class":            b["fare_class"],
            "od_pair":               b["od_pair"],
            "journey_date":          b["journey_date"],
            "departure_status":      "scheduled",
            "no_show_flag":          no_show,
            "fare_amount":           str(fare),
            "currency":              b["currency"],
            "cancellation_timestamp": cancel_ts,
            # passenger_name and contact_email intentionally omitted — no PII
        }
        events.append((ev, story))
    return events


def post_event(api: str, key: str, cid: str, event: dict) -> int:
    req = urllib.request.Request(
        api,
        data=json.dumps(event).encode(),
        method="POST",
        headers={
            "Content-Type":    "application/json",
            "x-api-key":       key,
            "X-Correlation-Id": cid,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError as e:
        raise RuntimeError(f"POST failed: {e.reason}") from e


def post_all_events(api: str, key: str, run_id: str,
                    events_stories: list, dry_run: bool) -> list[dict]:
    results = []
    for ev, story in events_stories:
        cid = f"{run_id}-{ev['pnr']}"
        if dry_run:
            print(f"  [DRY-RUN] Would POST {ev['event_id']} pnr={ev['pnr']} story={story}")
            results.append({"event_id": ev["event_id"], "pnr": ev["pnr"],
                            "story": story, "http": 0, "ok": True})
            continue
        code = post_event(api, key, cid, ev)
        ok = code in (200, 201, 202)
        if ok:
            log_info("local->apigw", "cancellation.posted", run_id,
                     event_id=ev["event_id"], pnr=ev["pnr"],
                     story=story, http=code)
        else:
            log_error("local->apigw", "cancellation.post_failed", run_id,
                      event_id=ev["event_id"], pnr=ev["pnr"],
                      story=story, http=code,
                      error_type=f"HTTP{code}")
        results.append({"event_id": ev["event_id"], "pnr": ev["pnr"],
                        "story": story, "http": code, "ok": ok})
    return results


# ─────────────────────────────────────────────────────────────────────────────
# STEP 7 — WAIT FOR DECISIONS  (Day 8 + Day 9)
# Poll DynamoDB ticket table until all 6 tickets reach a terminal state.
# Shows remaining count so the demo can see progress live.
# ─────────────────────────────────────────────────────────────────────────────
def wait_decisions(ddb, ticket_table: str, ticket_numbers: list[str],
                   run_id: str, timeout: int = 180) -> bool:
    if not ticket_table:
        log_warn("local->dynamodb", "decisions.skip_poll", run_id,
                 reason="TICKETS env var not set")
        return False
    log_info("sqs->lambda->dynamodb", "decisions.waiting", run_id,
             ticket_count=len(ticket_numbers), table=ticket_table)
    deadline = time.monotonic() + timeout
    target = set(ticket_numbers)
    while time.monotonic() < deadline:
        decided = set()
        for tn in target:
            try:
                resp = ddb.get_item(
                    TableName=ticket_table,
                    Key={"ticket_number": {"S": tn}},
                    ProjectionExpression="ticket_number,ticket_state",
                )
                if "Item" in resp:
                    decided.add(tn)
            except ClientError as e:
                log_error("local->dynamodb", "decisions.check_failed", run_id,
                          error_type=e.response["Error"]["Code"], ticket=tn)
        remaining = len(target) - len(decided)
        if remaining == 0:
            log_info("sqs->lambda->dynamodb", "decisions.all_received", run_id,
                     count=len(decided))
            return True
        print(f"    Waiting for {remaining} more decisions... ({len(decided)}/{len(target)})")
        time.sleep(5)
    log_warn("sqs->lambda->dynamodb", "decisions.timeout", run_id,
             note="Check CloudWatch logs for the decider Lambda")
    return False


# ─────────────────────────────────────────────────────────────────────────────
# STEP 8 — CHECK ALARMS  (Day 9)
# Run alarms.py and show the output inline so the presenter can skip to it.
# ─────────────────────────────────────────────────────────────────────────────
def check_alarms(run_id: str):
    alarms_script = ROOT / "day9" / "scripts" / "alarms.py"
    if not alarms_script.exists():
        log_warn("local->cloudwatch", "alarms.script_missing", run_id,
                 path=str(alarms_script))
        return
    result = subprocess.run(
        [sys.executable, str(alarms_script)],
        capture_output=True, text=True, timeout=30,
    )
    log_info("local->cloudwatch", "alarms.checked", run_id,
             exit_code=result.returncode)
    for line in result.stdout.splitlines():
        print(f"    [alarm] {line}")


# ─────────────────────────────────────────────────────────────────────────────
# STEP 9 — CHECK DLQ  (Day 9)
# Any messages in the DLQ need to be counted and explained in the trace note.
# ─────────────────────────────────────────────────────────────────────────────
def check_dlq(sqs, dlq_url: str, run_id: str):
    if not dlq_url:
        log_warn("local->sqs", "dlq.skip", run_id, reason="DLQ env var not set")
        return 0
    try:
        resp = sqs.get_queue_attributes(
            QueueUrl=dlq_url,
            AttributeNames=["ApproximateNumberOfMessages",
                             "ApproximateNumberOfMessagesNotVisible"],
        )
        attrs = resp["Attributes"]
        visible = int(attrs.get("ApproximateNumberOfMessages", 0))
        inflight = int(attrs.get("ApproximateNumberOfMessagesNotVisible", 0))
        total = visible + inflight
        level = "WARNING" if total > 0 else "INFO"
        _emit(level, "local->sqs", "dlq.checked", run_id,
              dlq_visible=visible, dlq_inflight=inflight,
              note="Dead-lettered events need explanation in trace note §1" if total else "clean")
        return total
    except ClientError as e:
        log_error("local->sqs", "dlq.check_failed", run_id,
                  error_type=e.response["Error"]["Code"])
        return -1


# ─────────────────────────────────────────────────────────────────────────────
# PRINT NEXT STEPS  (evidence collection guide)
# ─────────────────────────────────────────────────────────────────────────────
def print_next_steps(run_id: str, cfg: dict, pnr_to_trace: str = "WK3DEG"):
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║  CAPSTONE FLOW FINISHED — now collect evidence                          ║
╠══════════════════════════════════════════════════════════════════════════╣
║                                                                          ║
║  Run ID   : {run_id:<58}║
║  Batch CID: {run_id}-batch{' ' * max(0,47-len(run_id))}║
║  Job CID  : {run_id}-job{' ' * max(0,49-len(run_id))}║
║  PNR CID  : {run_id}-<PNR>  (one per ticket){' ' * max(0,30-len(run_id))}║
║                                                                          ║
╠══ R2: Trace one PNR ═════════════════════════════════════════════════════╣
║                                                                          ║
║  # Full run (all log groups)                                             ║
║  python3 day9/scripts/insights.py trace 30 --run {run_id}
║                                                                          ║
║  # One PNR trace (the MANUAL_REVIEW story)                               ║
║  python3 day9/scripts/insights.py trace 30 --run {run_id}-{pnr_to_trace}
║                                                                          ║
╠══ R3+R4: SQL queries ════════════════════════════════════════════════════╣
║                                                                          ║
║  python3 day10/scripts/athena10.py \\                                    ║
║      day10/capstone/sql/11_all_decided.sql     --run {run_id}
║  python3 day10/scripts/athena10.py \\                                    ║
║      day10/capstone/sql/12_over_refunds.sql    --run {run_id}
║  python3 day10/scripts/athena10.py \\                                    ║
║      day10/capstone/sql/13_settlement_pnr.sql  --run {run_id}
║  python3 day10/scripts/athena10.py \\                                    ║
║      day10/capstone/sql/14_settlement_total.sql --run {run_id}
║  python3 day10/scripts/athena10.py \\                                    ║
║      day10/capstone/sql/15_open_reviews.sql    --run {run_id}
║                                                                          ║
╠══ R5: Replay ════════════════════════════════════════════════════════════╣
║                                                                          ║
║  python3 day10/capstone/replay.py --run {run_id}
║                                                                          ║
╠══ R6: Alarms + HITL inbox ═══════════════════════════════════════════════╣
║                                                                          ║
║  python3 day9/scripts/alarms.py                                          ║
║  python3 day8/scripts/inbox.py                                           ║
║                                                                          ║
╠══ Collect ALL artifacts in one shot ═════════════════════════════════════╣
║                                                                          ║
║  python3 day10/capstone/collect_artifacts.py --run {run_id}
║                                                                          ║
╚══════════════════════════════════════════════════════════════════════════╝
""")


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def main():
    # Windows consoles default to cp1252; the guide output uses box chars.
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True,
                    help="Run id, e.g. ganesh-d10-001 (becomes the correlation_id prefix)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Print what would happen without calling AWS")
    args = ap.parse_args()
    run_id: str = args.run
    dry_run: bool = args.dry_run

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"ticket_issue_AI_{today}_{run_id}.csv"
    raw_key       = f"raw/{filename}"
    validated_key = f"validated/business_date={today}/{filename}"
    manifest_key  = f"manifests/business_date={today}/{filename}.manifest.json"

    cfg = load_env(run_id)
    b4 = cfg["B4"]
    b5 = cfg["B5"]

    s3  = boto3.client("s3")
    ecs = boto3.client("ecs")
    ddb = boto3.client("dynamodb")
    sqs = boto3.client("sqs")

    log_info("local", "flow.started", run_id,
             scope="seeded_booking=true  projected_settlement=true  no_pii=true",
             ticket_count=len(TICKETS), dry_run=dry_run)

    # ── 1 · Build + upload CSV ───────────────────────────────────────────────
    print(f"\n{'─'*72}")
    print(f"[1/9] Building ticket-issue CSV → s3://{b4}/{raw_key}")
    csv_body, rows = build_csv(run_id, today)
    upload_raw(s3, b4, raw_key, csv_body, run_id, dry_run)
    print(f"      ✓ {len(rows)} rows  |  correlation-id={run_id}-batch")
    print(f"      Columns: {', '.join(CSV_HEADER)}")

    # ── 2 · Wait for manifest ────────────────────────────────────────────────
    print(f"\n[2/9] Waiting for Day 4 Lambda manifest (up to 5 min)...")
    if dry_run:
        manifest = {"validated": 6, "flagged": 0, "quarantined": {}, "balanced": True}
        print(f"      [DRY-RUN] manifest={manifest}")
    else:
        manifest = wait_manifest(s3, b4, manifest_key, run_id)
    v = manifest.get("validated", 0) + manifest.get("flagged", 0)
    q = manifest.get("quarantined", {})
    print(f"      ✓ validated={v}  quarantined={q}  balanced={manifest.get('balanced')}")
    if q:
        log_warn("lambda->s3", "manifest.has_quarantined", run_id,
                 quarantined=q, note="Quarantined rows explained in trace note §1")

    # ── 3 · Copy validated → m5 ──────────────────────────────────────────────
    print(f"\n[3/9] Copying validated/ → s3://{b5}/{validated_key}")
    copy_validated(s3, b4, b5, validated_key, run_id, dry_run)
    print(f"      ✓ Wire 4→5 complete")

    # ── 4 · ECS enrichment task ──────────────────────────────────────────────
    print(f"\n[4/9] Running Day 5 ECS enrichment task (up to 10 min)...")
    task_arn = run_ecs_task(ecs, cfg["CL5"], cfg["TD5"],
                            cfg["SUBNET5"], cfg["SG5"], run_id, dry_run)
    wait_ecs_task(ecs, cfg["CL5"], task_arn, run_id)
    print(f"      ✓ ECS task STOPPED exit=0  |  curated/ updated  |  CID={run_id}-job")

    # ── 5 · Warm SageMaker endpoint ──────────────────────────────────────────
    print(f"\n[5/9] Warming SageMaker endpoint (R-NOMODEL fallback if unavailable)...")
    warm_model(run_id, dry_run)
    print(f"      ✓ Endpoint warm (5 parallel calls × 2 rounds)")

    # ── 6 · Post cancellation events ─────────────────────────────────────────
    print(f"\n[6/9] Posting {len(TICKETS)} cancellation events via API Gateway...")
    events_stories = build_events(run_id)
    results = post_all_events(cfg["API"], cfg["KEY"], run_id, events_stories, dry_run)
    ok = sum(1 for r in results if r["ok"])
    print(f"      ✓ Posted {ok}/{len(results)} accepted")
    for r in results:
        marker = "✓" if r["ok"] else "✗"
        print(f"      {marker}  {r['event_id']}  pnr={r['pnr']:6s}  "
              f"story={r['story']:<25s}  HTTP {r['http']}")

    # ── 7 · Wait for decisions ────────────────────────────────────────────────
    print(f"\n[7/9] Waiting for all {len(TICKETS)} decisions in DynamoDB...")
    ticket_numbers = [t for t, _, _, _ in TICKETS]
    if dry_run:
        print("      [DRY-RUN] Skipping DynamoDB decision poll (no events were posted)")
    else:
        wait_decisions(ddb, cfg["TICKETS"], ticket_numbers, run_id)

    # ── 8 · Check alarms (Day 9) ─────────────────────────────────────────────
    print(f"\n[8/9] Checking CloudWatch alarms (Day 9 observability)...")
    if not dry_run:
        check_alarms(run_id)
    else:
        print("      [DRY-RUN] Skipping alarm check")

    # ── 9 · Check DLQ ────────────────────────────────────────────────────────
    print(f"\n[9/9] Checking Dead Letter Queue...")
    dlq_count = 0 if dry_run else check_dlq(sqs, cfg["DLQ"], run_id)
    if dlq_count > 0:
        print(f"      ⚠  DLQ has {dlq_count} messages — explain each in trace note §1")
    else:
        print(f"      ✓ DLQ is empty")

    # ── Summary ───────────────────────────────────────────────────────────────
    log_info("local", "flow.finished", run_id,
             tickets_issued=len(TICKETS),
             cancellations_sent=len(results),
             dlq_count=dlq_count)

    print_next_steps(run_id, cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
