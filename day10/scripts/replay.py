#!/usr/bin/env python3
"""Lab 3: replay a window of the ARCHIVE back into the events queue (reference architecture hop 10, recovery mode).

    python3 day10/scripts/replay.py --run $L-d10-001 --dry-run     # what would be sent, sends nothing
    python3 day10/scripts/replay.py --run $L-d10-001               # send it

  - reads s3://$B/archive/ (today's and yesterday's partitions): every message the decider ever RECEIVED (step 5a)
  - keeps the lines whose correlation_id starts with the run id, de-duplicates by event_id
  - sorts them in the order the queue FIRST received them (SQS SentTimestamp of the first archived copy), so the
    replay repeats what happened. The reference architecture's (pnr, cancellation_timestamp, event_id) is a fallback
    for a window with no timestamps: a late event's cancellation time is older than the order it was processed in.
  - sends them one by one to the FIFO queue: MessageGroupId = pnr (per-PNR order, as the API does),
    MessageDeduplicationId = rp<replay_id>-<event_id>, correlation_id = <original>-rp<replay_id>
    (still starts with the run id, and one Logs Insights filter finds exactly THIS replay: --run rp<replay_id>)
The decider must turn every one of them into refund.duplicate_skipped: step 5b finds the stored decision. Nothing
new is decided, emitted or moved. Prove it with snapshot.py before and after.
In production this is a Fargate task (image in ECR) with its own role: s3:GetObject on archive/*, sqs:SendMessage on
the main queue. In the lab it runs from your terminal with the same reads and writes.
"""
import argparse
import gzip
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import boto3


def archived(run):
    s3, out = boto3.client("s3"), {}
    today = datetime.now(timezone.utc).date()
    for day in (today - timedelta(days=1), today):
        pages = s3.get_paginator("list_objects_v2").paginate(Bucket=os.environ["B"], Prefix=f"archive/ingest_dt={day}/")
        for page in pages:
            for obj in page.get("Contents", []):
                data = s3.get_object(Bucket=os.environ["B"], Key=obj["Key"])["Body"].read()
                text = gzip.decompress(data).decode() if data[:2] == b"\x1f\x8b" else data.decode()
                for line in text.splitlines():
                    try:
                        rec = json.loads(line)
                        if not str(rec.get("correlation_id", "")).startswith(run):
                            continue
                        ev = json.loads(rec["body"])
                    except (ValueError, KeyError, TypeError):
                        continue                         # an invalid body was quarantined at the time: not replayed
                    if isinstance(ev, dict) and ev.get("event_id"):
                        sent = int(rec.get("sent_timestamp") or 0)
                        cid = rec["correlation_id"].split("-rp", 1)[0]          # the original, not an earlier replay's
                        old = out.get(ev["event_id"])
                        if old is None or sent < old[3]:                      # keep the FIRST time it was received
                            out[ev["event_id"]] = (ev, cid, rec["body"], sent)
    return sorted(out.values(), key=lambda x: (x[3], x[0].get("pnr", ""), x[0].get("cancellation_timestamp", ""),
                                               x[0]["event_id"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if not os.environ.get("B") or not os.environ.get("Q"):
        sys.exit("B / Q not set: source day10/scripts/env.sh <your-id> first")
    items = archived(a.run)
    if not items:
        print(f"no archived events for {a.run} (today or yesterday): the archive is written by Firehose about 60 s "
              "after the decider received them")
        return 1
    replay_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    sqs = boto3.client("sqs")
    for ev, cid, body, _ in items:
        cid = f"{cid}-rp{replay_id}"
        line = f"{ev['event_id']:<16} pnr {ev.get('pnr', '?')}  correlation {cid}"
        if a.dry_run:
            print(f"  would send  {line}")
            continue
        sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=body, MessageGroupId=ev.get("pnr") or "replay",
                         MessageDeduplicationId=f"rp{replay_id}-{ev['event_id']}",
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        print(f"  sent        {line}")
    if a.dry_run:
        print(f"{len(items)} archived event(s) for {a.run} would replay, in the order first received.")
        return 0
    print(f"{len(items)} archived event(s) for {a.run} replayed as rp{replay_id}. Then, about 2 minutes later:\n"
          f"  python3 day10/scripts/snapshot.py --run {a.run} --compare before --replay rp{replay_id} --expect {len(items)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
