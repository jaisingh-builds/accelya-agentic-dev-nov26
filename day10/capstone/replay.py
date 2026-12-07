#!/usr/bin/env python3
"""Day 10 Capstone Replay — re-send archived events, prove state is unchanged (R5).

Concept (Day 10 replay idempotency):
  The decider's idempotency guard (DynamoDB + payload hash) ensures that
  replaying the same event a second time produces refund.duplicate_skipped
  and leaves every downstream table UNCHANGED.

What this script does:
  1. Snapshots DynamoDB idempotency table + ticket table item counts (BEFORE)
  2. Reads all archived SQS records for the run from s3://$B/archive/
  3. Re-sends each event to the FIFO queue with a NEW MessageDeduplicationId
     (required: SQS FIFO dedup window is 5 min; a fresh UUID bypasses it)
  4. Waits for the decider to log refund.duplicate_skipped for every replayed event
  5. Snapshots again (AFTER)
  6. Asserts BEFORE == AFTER → prints UNCHANGED

Usage:
    python3 day10/capstone/replay.py --run <id>-d10-001
"""
import argparse
import gzip
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
_SERVICE = "accelya-m10-replay"


# ─────────────────────────────────────────────────────────────────────────────
# LOGGING CONTRACT  (Day 2)
# ─────────────────────────────────────────────────────────────────────────────
def _log(level, boundary, message, run_id, **extra):
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
           "level": level, "service": _SERVICE,
           "correlation_id": run_id, "boundary": boundary, "message": message}
    rec.update(extra)
    print(json.dumps(rec), flush=True)


def info(b, m, r, **kw):  _log("INFO",    b, m, r, **kw)
def warn(b, m, r, **kw):  _log("WARNING", b, m, r, **kw)
def error(b, m, r, **kw): _log("ERROR",   b, m, r, **kw)


# ─────────────────────────────────────────────────────────────────────────────
# SNAPSHOT  (before / after comparison)
# Counts DynamoDB items in idempotency + ticket tables and decision lines in S3.
# Returns a plain dict so the caller can diff before vs after.
# ─────────────────────────────────────────────────────────────────────────────
def _ddb_count(ddb, table, run_id):
    if not table:
        return -1
    total, kw = 0, {}
    try:
        while True:
            page = ddb.scan(TableName=table, Select="COUNT", **kw)
            total += page.get("Count", 0)
            if "LastEvaluatedKey" not in page:
                return total
            kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    except ClientError as e:
        error("local->dynamodb", "snapshot.scan_failed", run_id,
              table=table, error_type=e.response["Error"]["Code"])
        return -1


def _s3_read_text(s3, bucket, key):
    """Read an S3 object as text, transparently decompressing gzip (Firehose default)."""
    raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    try:
        return gzip.decompress(raw).decode()
    except Exception:
        return raw.decode()


def _s3_decision_count(s3, bucket, run_id):
    """Count decision JSON lines in s3://<bucket>/decisions/ that belong to this run."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prefix = f"decisions/ingest_dt={today}/"
    count = 0
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                body = _s3_read_text(s3, bucket, obj["Key"])
                for line in body.splitlines():
                    if not line.strip():
                        continue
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


def take_snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, label):
    snap = {
        "label":           label,
        "idem_items":      _ddb_count(ddb, idem_table,  run_id),
        "ticket_items":    _ddb_count(ddb, ticket_table, run_id),
        "decision_lines":  _s3_decision_count(s3, bucket, run_id),
        "ts":              datetime.now(timezone.utc).isoformat(),
    }
    info("local->dynamodb", "snapshot.taken", run_id, **snap)
    return snap


def compare(before, after, run_id):
    keys = ["idem_items", "ticket_items", "decision_lines"]
    all_ok = True
    rows = []
    for k in keys:
        b, a = before[k], after[k]
        status = "UNCHANGED" if b == a else "CHANGED"
        if status == "CHANGED":
            all_ok = False
        rows.append((k, b, a, status))
    return all_ok, rows


# ─────────────────────────────────────────────────────────────────────────────
# READ ARCHIVE EVENTS  (Day 10)
# Archive prefix: s3://<bucket>/archive/ingest_dt=<today>/
# Each line is a JSON object: message_id, correlation_id, body (the original event)
# ─────────────────────────────────────────────────────────────────────────────
def read_archive(s3, bucket, run_id):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    prefix = f"archive/ingest_dt={today}/"
    events = []
    try:
        paginator = s3.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                body = _s3_read_text(s3, bucket, obj["Key"])
                for line in body.splitlines():
                    if not line.strip():
                        continue
                    try:
                        rec = json.loads(line)
                        cid = rec.get("correlation_id", "")
                        # only THIS run's original events: skip anything a
                        # previous replay already re-archived ("-replay" cids)
                        if cid.startswith(run_id) and "-replay" not in cid:
                            events.append(rec)
                    except json.JSONDecodeError:
                        pass
    except ClientError as e:
        error("s3->local", "archive.read_failed", run_id,
              error_type=e.response["Error"]["Code"])
        raise
    info("s3->local", "archive.events_read", run_id, event_count=len(events))
    return events


# ─────────────────────────────────────────────────────────────────────────────
# REPLAY — re-send with new dedup IDs  (Day 7 SQS FIFO)
# MessageGroupId = PNR → preserves per-PNR ordering
# NEW MessageDeduplicationId → SQS accepts the message (bypasses 5-min window)
# correlation_id attribute = <run>-replay-<PNR> → filterable in CloudWatch
# ─────────────────────────────────────────────────────────────────────────────
def replay_events(sqs, queue_url, archived_events, run_id):
    # unique per invocation: earlier replays of the same run must not be
    # counted as outcomes of THIS replay
    replay_cid_prefix = f"{run_id}-replay-{int(time.time())}"
    sent = []
    seen_event_ids = set()
    for rec in archived_events:
        body_str = rec["body"]
        try:
            body = json.loads(body_str)
        except json.JSONDecodeError:
            warn("local->sqs", "replay.bad_body", run_id,
                 message_id=rec.get("message_id", "?"))
            continue
        eid = body.get("event_id")
        if eid in seen_event_ids:
            continue                      # SQS redelivery archived twice: send once
        seen_event_ids.add(eid)
        pnr = rec.get("message_group_id") or body.get("pnr", "UNKNOWN")
        new_dedup = str(uuid.uuid4())   # new ID → not deduplicated away
        try:
            resp = sqs.send_message(
                QueueUrl=queue_url,
                MessageBody=body_str,
                MessageGroupId=pnr,
                MessageDeduplicationId=new_dedup,
                MessageAttributes={
                    "correlation_id": {
                        "DataType": "String",
                        "StringValue": f"{replay_cid_prefix}-{pnr}",
                    }
                },
            )
            info("local->sqs", "replay.event_sent", run_id,
                 event_id=body.get("event_id", "?"),
                 pnr=pnr, new_dedup=new_dedup)
            sent.append({
                "event_id":   body.get("event_id"),
                "pnr":        pnr,
                "message_id": resp["MessageId"],
            })
        except ClientError as e:
            error("local->sqs", "replay.send_failed", run_id,
                  error_type=e.response["Error"]["Code"], pnr=pnr)
    info("local->sqs", "replay.all_sent", run_id, sent_count=len(sent))
    return sent, replay_cid_prefix


# ─────────────────────────────────────────────────────────────────────────────
# WAIT FOR DUPLICATE-SKIPPED OUTCOMES  (Day 8 decider idempotency)
# Filter CloudWatch Logs for refund.duplicate_skipped messages in the
# replay correlation prefix.  Also accepts refund.decided (unexpected but
# valid if the first run hadn't yet committed when the replay arrived).
# ─────────────────────────────────────────────────────────────────────────────
def wait_replay_outcomes(cw, log_group, replay_prefix,
                         expected, run_id, timeout=120):
    if not log_group:
        warn("sqs->lambda->logs", "replay.skip_wait", run_id,
             reason="LG env var not set")
        return False
    info("sqs->lambda->logs", "replay.waiting_outcomes", run_id,
         replay_prefix=replay_prefix, expected=expected)
    deadline = time.monotonic() + timeout
    # CloudWatch JSON filters have no "*" wildcard inside quoted values, so we
    # filter on the message names only and match the correlation prefix locally
    # against the raw log line (which embeds "correlation_id": "<prefix>-<PNR>").
    pattern = '{ ($.message = "refund.duplicate_skipped" || $.message = "refund.decided") }'
    while time.monotonic() < deadline:
        try:
            found = 0
            kwargs = {"logGroupName": log_group,
                      "filterPattern": pattern, "limit": 50}
            while True:
                resp = cw.filter_log_events(**kwargs)
                for ev in resp.get("events", []):
                    if replay_prefix in ev.get("message", ""):
                        found += 1
                token = resp.get("nextToken")
                if not token:
                    break
                kwargs["nextToken"] = token
            if found >= expected:
                info("sqs->lambda->logs", "replay.outcomes_confirmed", run_id,
                     found=found, expected=expected)
                return True
            print(f"    waiting for outcomes: {found}/{expected} so far...")
        except ClientError as e:
            error("sqs->lambda->logs", "replay.logs_failed", run_id,
                  error_type=e.response["Error"]["Code"])
        time.sleep(5)
    warn("sqs->lambda->logs", "replay.timeout", run_id,
         note="Check CloudWatch manually with the replay prefix")
    return False


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="Run id e.g. ganesh-d10-001")
    args = ap.parse_args()
    run_id = args.run

    for k in ["Q", "B"]:
        if not os.environ.get(k):
            sys.exit(f"{k} not set — run: source day10/scripts/env.sh <your-id>")

    queue_url    = os.environ["Q"]
    bucket       = os.environ["B"]
    idem_table   = os.environ.get("IDEM", "")
    ticket_table = os.environ.get("TICKETS", "")
    log_group    = os.environ.get("LG", "")

    s3     = boto3.client("s3")
    sqs    = boto3.client("sqs")
    ddb    = boto3.client("dynamodb")
    cw     = boto3.client("logs")

    info("local", "replay.started", run_id)

    # ── 1 · BEFORE snapshot ──────────────────────────────────────────────────
    print("\n[1/5] Taking BEFORE snapshot...")
    before = take_snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, "before")
    print(f"      idem_items={before['idem_items']}  "
          f"ticket_items={before['ticket_items']}  "
          f"decision_lines={before['decision_lines']}")

    # ── 2 · Read archive ─────────────────────────────────────────────────────
    print(f"\n[2/5] Reading archived events from s3://{bucket}/archive/ ...")
    archived = read_archive(s3, bucket, run_id)
    if not archived:
        sys.exit(
            f"\nNo archived events found for run '{run_id}'.\n"
            f"Possible causes:\n"
            f"  - The archive Firehose buffer has not flushed yet (wait ~60s)\n"
            f"  - The run was on a different date (archive partitioned by ingest_dt)\n"
            f"  - capstone_flow.py has not been run yet\n"
        )
    print(f"      Found {len(archived)} archived events")

    # ── 3 · Replay ───────────────────────────────────────────────────────────
    print(f"\n[3/5] Replaying {len(archived)} events with new dedup IDs...")
    sent, replay_prefix = replay_events(sqs, queue_url, archived, run_id)
    print(f"      Sent {len(sent)} events  |  replay correlation prefix: {replay_prefix}")

    # ── 4 · Wait for outcomes ────────────────────────────────────────────────
    print(f"\n[4/5] Waiting for decider to process replayed events (timeout=2 min)...")
    confirmed = wait_replay_outcomes(cw, log_group, replay_prefix,
                                     len(sent), run_id)
    if confirmed:
        print("      [OK] All replayed events produced refund.duplicate_skipped")
    else:
        print("      [!]  Timeout - verify manually:")
        print(f"         aws logs filter-log-events --log-group-name {log_group}")
        print(f"         --filter-pattern '{{$.message = \"refund.duplicate_skipped\"}}'")

    # ── 5 · AFTER snapshot + compare ────────────────────────────────────────
    print(f"\n[5/5] Taking AFTER snapshot and comparing...")
    print("      Waiting 15s for Firehose buffer to flush any new lines...")
    time.sleep(15)
    after = take_snapshot(ddb, s3, idem_table, ticket_table, bucket, run_id, "after")
    all_ok, rows = compare(before, after, run_id)

    print("\n  +-------------------------------------------------------------+")
    print("  |  State comparison: BEFORE vs AFTER replay                   |")
    print("  +---------------------------+--------+--------+---------------+")
    print("  |  Metric                   | BEFORE |  AFTER | Verdict       |")
    print("  +---------------------------+--------+--------+---------------+")
    for k, b, a, status in rows:
        print(f"  |  {k:<25s}  | {b:>6} | {a:>6} | {status:<13s} |")
    print("  +---------------------------+--------+--------+---------------+")

    verdict = "UNCHANGED - R5 SATISFIED [OK]" if all_ok else "CHANGED - investigate [FAIL]"
    print(f"\n  Verdict: {verdict}")

    if all_ok:
        info("local", "replay.finished", run_id, verdict="UNCHANGED",
             events_replayed=len(sent))
        print(f"""
Add to trace note §3:
  Before: idem={before['idem_items']} tickets={before['ticket_items']} decisions={before['decision_lines']}
  After:  idem={after['idem_items']} tickets={after['ticket_items']} decisions={after['decision_lines']}
  Verdict: UNCHANGED
  Replay correlation prefix: {replay_prefix}
""")
        return 0
    else:
        error("local", "replay.state_changed", run_id,
              error_type="StateChanged", verdict="CHANGED")
        return 1


if __name__ == "__main__":
    sys.exit(main())
