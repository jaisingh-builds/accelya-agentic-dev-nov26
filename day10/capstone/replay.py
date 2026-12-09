#!/usr/bin/env python3
"""Lab 3 (R5): replay a run's events from the archive and prove the downstream state did not change.

    python3 day10/capstone/replay.py --run $L-d10-001              # replay, wait for every outcome, compare
    python3 day10/capstone/replay.py --run $L-d10-001 --tag r2     # a second replay (new dedup ids, new correlation)

1  read    s3://$B/archive/ (Firehose, gzip JSON lines): the run's ORIGINAL deliveries (correlation_id = <run>-<PNR>,
           earlier replays excluded), one event per event_id, body exactly as archived
2  before  fingerprint of the idempotency table $IDEM, the ticket table $TICKETS and the decisions/ prefix of $B
3  send    each body again to the FIFO queue $Q: MessageGroupId = PNR, a NEW MessageDeduplicationId
           (replay-<tag>-<event_id>), correlation_id = <run>-replay-<tag>-<PNR> (filterable in the decider log)
4  wait    until EVERY replayed event_id has an outcome line in the decider log ($LG), then one Firehose buffer more
5  after   the same fingerprint again; verdict UNCHANGED only if all three match AND every outcome is
           refund.duplicate_skipped
Writes day10/runs/<run>-replay-<tag>.json (git-ignored). Prints identifiers, counts and hashes only.
Exit 0 = UNCHANGED; 1 = CHANGED or an outcome missing / not a duplicate skip; 2 = environment not set.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
OUTCOMES = {"refund.duplicate_skipped", "refund.reemitted", "refund.decided", "refund.conflict", "event.rejected"}
FIREHOSE_BUFFER_S = 75          # decisions/ is delivered by Firehose with a 60 s buffer: wait past it before "after"


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"not set: {' '.join(missing)}  ->  source day10/scripts/env.sh <your-id>")
        sys.exit(2)
    return [os.environ[n] for n in names]


# ---------- 1: read the archive ----------
def archived_events(s3, bucket, run):
    """{event_id: (pnr, body)} for the run's original deliveries, first delivery wins."""
    prefix = f"{run}-"
    replay = f"{run}-replay-"
    events, keys = {}, []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="archive/"):
        keys += [o["Key"] for o in page.get("Contents", [])]
    for key in sorted(keys):
        raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
        text = gzip.decompress(raw).decode("utf-8") if raw[:2] == b"\x1f\x8b" else raw.decode("utf-8")
        for line in text.splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = rec.get("correlation_id") or ""
            if not cid.startswith(prefix) or cid.startswith(replay):
                continue
            try:
                body = json.loads(rec["body"])
            except (TypeError, ValueError):
                continue                    # an unparseable body can't be replayed as an event: counted below
            eid = body.get("event_id")
            if eid and eid not in events:
                events[eid] = (body.get("pnr") or rec.get("message_group_id"), rec["body"])
    return events


# ---------- 2 / 5: fingerprint ----------
def scan_table(ddb, table):
    items, kw = [], {}
    while True:
        page = ddb.scan(TableName=table, ConsistentRead=True, **kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def digest(rows):
    blob = "\n".join(sorted(json.dumps(r, sort_keys=True, separators=(",", ":")) for r in rows))
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def fingerprint(ddb, s3, idem, tickets, bucket):
    idem_items, ticket_items = scan_table(ddb, idem), scan_table(ddb, tickets)
    objs = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="decisions/"):
        objs += [{"key": o["Key"], "etag": o["ETag"], "size": o["Size"]} for o in page.get("Contents", [])]
    return {"idempotency": {"items": len(idem_items), "sha256": digest(idem_items)},
            "tickets": {"items": len(ticket_items), "sha256": digest(ticket_items)},
            "decisions": {"objects": len(objs), "sha256": digest(objs)}}


# ---------- 3: send ----------
def send(sqs, queue, run, tag, events):
    sent = []
    for eid, (pnr, body) in sorted(events.items()):
        cid = f"{run}-replay-{tag}-{pnr}"
        sqs.send_message(QueueUrl=queue, MessageBody=body, MessageGroupId=pnr,
                         MessageDeduplicationId=f"replay-{tag}-{eid}"[:128],
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"event_id": eid, "pnr": pnr, "correlation_id": cid})
    return sent


# ---------- 4: wait for outcomes ----------
def outcomes(logs, group, run, tag, since_ms):
    """{event_id: message} for decider outcome lines of THIS replay (correlation_id prefix <run>-replay-<tag>-)."""
    prefix = f"{run}-replay-{tag}-"
    found, kw = {}, {}
    while True:
        page = logs.filter_log_events(logGroupName=group, startTime=since_ms, filterPattern=f'"{prefix}"', **kw)
        for ev in page.get("events", []):
            try:
                line = json.loads(ev["message"][ev["message"].index("{"):])
            except ValueError:
                continue
            if line.get("message") in OUTCOMES and str(line.get("correlation_id", "")).startswith(prefix):
                found.setdefault(line.get("event_id"), line["message"])
        if not page.get("nextToken"):
            return found
        kw["nextToken"] = page["nextToken"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--tag", default="r1", help="replay tag: a new tag = new dedup ids and correlation ids")
    ap.add_argument("--timeout", type=int, default=420, help="seconds to wait for every outcome")
    a = ap.parse_args()
    bucket, queue, idem, tickets, group = need("B", "Q", "IDEM", "TICKETS", "LG")
    s3, ddb, sqs, logs = boto3.client("s3"), boto3.client("dynamodb"), boto3.client("sqs"), boto3.client("logs")
    report = {"run": a.run, "tag": a.tag, "started": datetime.now(timezone.utc).isoformat()}

    try:
        events = archived_events(s3, bucket, a.run)
        if not events:
            print(f"no archived events for {a.run}: run the flow first, and allow ~60 s for the Firehose archive")
            return 1
        print(f"1  archive   {len(events)} original events for {a.run}")

        before = fingerprint(ddb, s3, idem, tickets, bucket)
        report["before"] = before
        print(f"2  before    {json.dumps(before)}")

        since = int(time.time() * 1000) - 5000
        sent = send(sqs, queue, a.run, a.tag, events)
        report["sent"] = sent
        print(f"3  replayed  {len(sent)} events to {queue.rsplit('/', 1)[-1]}  (correlation {a.run}-replay-{a.tag}-<PNR>)")

        want, got = {s["event_id"] for s in sent}, {}
        deadline = time.monotonic() + a.timeout
        while time.monotonic() < deadline:
            got = outcomes(logs, group, a.run, a.tag, since)
            if want <= set(got):
                break
            time.sleep(15)
        missing = sorted(want - set(got))
        report["outcomes"] = got
        tally = {}
        for m in got.values():
            tally[m] = tally.get(m, 0) + 1
        print(f"4  outcomes  {tally}" + (f"  MISSING {missing}" if missing else "  (all events)"))
        if not missing:
            time.sleep(FIREHOSE_BUFFER_S)

        after = fingerprint(ddb, s3, idem, tickets, bucket)
        report["after"] = after
        print(f"5  after     {json.dumps(after)}")
    except ClientError as e:
        print(f"FAILED  AWS {e.response['Error']['Code']} in {e.operation_name}")
        return 1

    same = before == after
    all_skipped = not missing and all(m == "refund.duplicate_skipped" for m in got.values())
    verdict = "UNCHANGED" if same and all_skipped else "CHANGED" if not same else "INCOMPLETE"
    report["verdict"] = verdict
    for part in ("idempotency", "tickets", "decisions"):
        print(f"   {part:<12} {'same' if before[part] == after[part] else 'DIFFERENT'}")
    print(f"verdict {verdict}: state {'identical' if same else 'changed'}, "
          f"{tally.get('refund.duplicate_skipped', 0)}/{len(sent)} refund.duplicate_skipped")
    RUNS.mkdir(exist_ok=True)
    (RUNS / f"{a.run}-replay-{a.tag}.json").write_text(json.dumps(report, indent=1) + "\n")
    print(f"-> day10/runs/{a.run}-replay-{a.tag}.json")
    return 0 if verdict == "UNCHANGED" else 1


if __name__ == "__main__":
    sys.exit(main())
