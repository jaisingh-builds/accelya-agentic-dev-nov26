#!/usr/bin/env python3
"""Capstone R5: replay a run's events from the archive, then prove the downstream state did not change.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/replay.py --run $L-d10-001            # replay, wait for every outcome, compare
    python3 day10/capstone/replay.py --run $L-d10-001 --dry-run  # only show what would be replayed

1. Read the run's ORIGINAL events from s3://$B/archive/ (the raw body, exactly as the queue received it).
2. Fingerprint the downstream state BEFORE: the idempotency table, the ticket-state table, the run's decision records.
3. Send every event again to the FIFO queue $Q: MessageGroupId = PNR, a NEW MessageDeduplicationId (the 5-minute FIFO
   window must not swallow it), and a correlation_id of its own: <run>-replay-<UTC timestamp>.
4. Wait for ALL replayed events to have an outcome in the decider's log (refund.duplicate_skipped expected for each).
5. Fingerprint AFTER (decisions/ is written by Firehose, so wait for its buffer) and compare.
What a replay legitimately changes: the ARCHIVE (step 5a archives every record it receives, replays included).
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "capstone" / "runs"
OUTCOMES = {"refund.duplicate_skipped", "refund.reemitted", "refund.decided", "refund.conflict",
            "event.rejected", "event.retrying", "event.dead_lettering"}
FIREHOSE_BUFFER_S = 75


def need(*names):
    missing = [n for n in names if not os.environ.get(n) or os.environ[n] == "none"]
    if missing:
        sys.exit(f"not set: {', '.join(missing)}. Run: source day10/scripts/env.sh <your-id>")
    return [os.environ[n] for n in names]


def log(msg):
    print(f"  {msg}", flush=True)


def decider_log_group():
    """$LG, unless Git Bash rewrote the leading slash into a Windows path (export MSYS2_ENV_CONV_EXCL=LG avoids it)."""
    lg = os.environ.get("LG", "")
    return lg if lg.startswith("/aws/") else f"/aws/lambda/accelya-m8-{os.environ['L']}-refund-decider"


def s3_lines(s3, bucket, prefix):
    """Every JSON line under a Firehose prefix (gzip or plain), as dicts; lines that are not JSON are skipped."""
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            if o["Size"] == 0:
                continue
            body = s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read()
            if o["Key"].endswith(".gz") or body[:2] == b"\x1f\x8b":
                body = gzip.decompress(body)
            for line in body.decode("utf-8", "replace").splitlines():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    return out


def scan(table):
    ddb, items, kw = boto3.client("dynamodb"), [], {}
    while True:
        page = ddb.scan(TableName=table, ConsistentRead=True, **kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def digest(rows):
    return hashlib.sha256("\n".join(sorted(json.dumps(r, sort_keys=True) for r in rows)).encode()).hexdigest()[:16]


def fingerprint(s3, bucket, idem, tickets, run):
    """Counts and hashes of what must NOT move: idempotency rows, ticket states, the run's decision records."""
    i = [{"event_id": x["event_id"]["S"], "payload_sha256": x["payload_sha256"]["S"], "emitted": x["emitted"]["BOOL"]}
         for x in scan(idem)]
    t = [{"ticket_number": x["ticket_number"]["S"], "state": x["state"]["S"], "version": x["version"]["N"],
          "last_event_id": x.get("last_event_id", {}).get("S")} for x in scan(tickets)]
    d = [{k: x.get(k) for k in ("decision_id", "event_id", "decision", "refund_rule_id", "refund_amount")}
         for x in s3_lines(s3, bucket, "decisions/") if str(x.get("correlation_id", "")).startswith(run + "-")]
    return {"idempotency": [len(i), digest(i)], "tickets": [len(t), digest(t)], "decisions": [len(d), digest(d)]}


def run_events(s3, bucket, run, wanted):
    """The run's original events from the archive: event_id -> (pnr, body, order). Replays of earlier replays are left out."""
    found = {}
    for r in s3_lines(s3, bucket, "archive/"):
        cid = str(r.get("correlation_id", ""))
        if not cid.startswith(run + "-") or "-replay-" in cid:
            continue
        try:
            ev = json.loads(r["body"])
            found.setdefault(ev["event_id"], (ev["pnr"], r["body"], int(r.get("sent_timestamp") or 0)))
        except (ValueError, KeyError, TypeError):
            pass
    missing = [e for e in wanted if e not in found]
    return dict(sorted(found.items(), key=lambda kv: kv[1][2])), missing


def outcomes_of(logs, group, cid, since_ms):
    seen = {}
    kw = {"logGroupName": group, "startTime": since_ms, "filterPattern": f'"{cid}"'}
    while True:
        page = logs.filter_log_events(**kw)
        for e in page["events"]:
            try:
                m = json.loads(e["message"])
            except ValueError:
                continue
            if m.get("correlation_id") == cid and m.get("message") in OUTCOMES and m.get("event_id"):
                seen.setdefault(m["event_id"], []).append(m["message"])
        if "nextToken" not in page:
            return seen
        kw["nextToken"] = page["nextToken"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    bucket, q, idem, tickets = need("B", "Q", "IDEM", "TICKETS")
    s3, sqs, logs = boto3.client("s3"), boto3.client("sqs"), boto3.client("logs")
    record = RUNS / f"{a.run}.json"
    wanted = [s["event_id"] for s in json.loads(record.read_text()).get("sent", [])] if record.exists() else []

    events, missing = run_events(s3, bucket, a.run, wanted)
    if missing:
        sys.exit(f"{len(missing)} of the run's events are not in the archive yet: {missing}. Firehose writes in 60 s buffers: wait and retry.")
    if not events:
        sys.exit(f"no archived events for run {a.run} in s3://{bucket}/archive/")
    log(f"1. archive: {len(events)} original events of run {a.run}: {list(events)}")
    if a.dry_run:
        return 0

    before = fingerprint(s3, bucket, idem, tickets, a.run)
    log(f"2. before: idempotency {before['idempotency']}  tickets {before['tickets']}  decisions {before['decisions']}")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
    cid = f"{a.run}-replay-{stamp}"
    started = int(time.time() * 1000) - 5000
    batch = []
    for n, (eid, (pnr, body, _)) in enumerate(events.items()):
        batch.append({"Id": str(n), "MessageBody": body, "MessageGroupId": pnr,
                      "MessageDeduplicationId": f"replay-{stamp}-{eid}",
                      "MessageAttributes": {"correlation_id": {"DataType": "String", "StringValue": cid}}})
    failed = 0
    for i in range(0, len(batch), 10):                   # one SendMessageBatch holds up to 10; the order inside a PNR is kept
        resp = sqs.send_message_batch(QueueUrl=q, Entries=batch[i:i + 10])
        failed += len(resp.get("Failed", []))
    if failed:
        sys.exit(f"{failed} replay messages were not accepted by the queue")
    log(f"3. replayed {len(batch)} events to the FIFO queue, correlation_id {cid}")

    group, deadline, seen = decider_log_group(), time.time() + 360, {}
    while time.time() < deadline:
        seen = outcomes_of(logs, group, cid, started)
        if len(seen) >= len(events):
            break
        time.sleep(10)
    tally = {}
    for msgs in seen.values():
        for m in msgs:
            tally[m] = tally.get(m, 0) + 1
    log(f"4. outcomes in the decider log: {len(seen)}/{len(events)} events  {tally}")
    if len(seen) < len(events):
        log(f"   NOT every replayed event has an outcome yet: {sorted(set(events) - set(seen))}: do not judge the state yet")

    log(f"5. waiting {FIREHOSE_BUFFER_S} s for Firehose to flush decisions/ before the second fingerprint ...")
    time.sleep(FIREHOSE_BUFFER_S)
    after = fingerprint(s3, bucket, idem, tickets, a.run)
    log(f"   after:  idempotency {after['idempotency']}  tickets {after['tickets']}  decisions {after['decisions']}")

    unchanged = before == after
    skipped = tally.get("refund.duplicate_skipped", 0)
    all_skipped = len(seen) == len(events) and skipped == len(events) and len(tally) == 1
    verdict = "REPLAY IDEMPOTENT" if unchanged and all_skipped else "STATE CHANGED OR OUTCOMES INCOMPLETE"
    print(f"verdict: {verdict}  (state {'unchanged' if unchanged else 'DIFFERENT'}; "
          f"{skipped}/{len(events)} refund.duplicate_skipped)")
    out = {"run": a.run, "replay_correlation_id": cid, "events": list(events), "before": before, "after": after,
           "outcomes": tally, "events_with_outcome": len(seen), "verdict": verdict}
    (RUNS / f"{a.run}.replay.json").write_text(json.dumps(out, indent=1) + "\n")
    print(f"evidence -> day10/capstone/runs/{a.run}.replay.json")
    print(f"next: python3 day9/scripts/insights.py trace 30 --run {cid}")
    return 0 if verdict == "REPLAY IDEMPOTENT" else 1


if __name__ == "__main__":
    sys.exit(main())
