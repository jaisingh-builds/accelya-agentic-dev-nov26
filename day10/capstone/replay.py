#!/usr/bin/env python3
"""Day 10 capstone, Lab 3: replay a run from the archive and prove the downstream state did not change.

    source day10/scripts/env.sh $L
    python3 day10/capstone/replay.py --run $L-d10-001 --dry-run   # list what would be replayed, send nothing
    python3 day10/capstone/replay.py --run $L-d10-001             # fingerprint, replay, wait, fingerprint, compare

What it does
  1  read the run's ORIGINAL events from s3://$B/archive/ (every message the queue received, step 5a)
  2  fingerprint the downstream state: idempotency table, ticket table, decision records in decisions/
  3  send each event again to the FIFO queue $Q: MessageGroupId = PNR (order per ticket), a NEW MessageDeduplicationId
     (SQS would otherwise drop it for 5 minutes), correlation_id <run>-replay-<PNR> (filter on it in the logs)
  4  wait until the queue is empty and EVERY replayed event has an outcome in the decider log (not a sample, not a count of 1)
  5  fingerprint again and compare. The claim: all outcomes are refund.duplicate_skipped, and the state is identical.

Why it is safe: step 5b of the decider. Same event_id + same payload hash -> refund.duplicate_skipped, nothing emitted,
nothing written. The replay sends the SAME body, so the hash matches. (A changed body for a known event_id is R-CONFLICT.)
Output is identifiers and counts only. Exit 0 = every claim holds, 1 = something differs, 2 = could not finish.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone

import boto3

RUN_ID = re.compile(r"^[A-Za-z0-9-]{3,30}$")


def need(*names):
    missing = [n for n in names if os.environ.get(n, "").lower() in ("", "none")]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id>")


def s3_lines(s3, bucket, prefix):
    """Every JSON line under a Firehose prefix (gzip or plain), as (key, dict)."""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            raw = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            for line in raw.decode("utf-8").splitlines():
                line = line.strip()
                if line:
                    try:
                        yield obj["Key"], json.loads(line)
                    except json.JSONDecodeError:
                        continue


def original_events(s3, run):
    """The run's events as first received: one per event_id, the archive's own message group and body."""
    out = {}
    for _, rec in s3_lines(s3, os.environ["B"], "archive/"):
        cid = rec.get("correlation_id", "")
        if not cid.startswith(f"{run}-") or cid.startswith(f"{run}-replay-"):
            continue
        try:
            eid = json.loads(rec["body"])["event_id"]
        except (KeyError, ValueError, TypeError):
            continue
        out.setdefault(eid, rec)
    return out


def table_digest(ddb, table):
    """(item count, sha256 of every item in a canonical order). An unchanged table gives an identical pair."""
    items, kw = [], {}
    while True:
        page = ddb.scan(TableName=table, **kw)
        items += [json.dumps(i, sort_keys=True) for i in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return len(items), hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()[:16]


def fingerprint(s3, ddb):
    n_idem, h_idem = table_digest(ddb, os.environ["IDEM"])
    n_tix, h_tix = table_digest(ddb, os.environ["TICKETS"])
    ids = sorted(rec.get("decision_id", "") for _, rec in s3_lines(s3, os.environ["B"], "decisions/"))
    return {"idempotency_items": n_idem, "idempotency_sha": h_idem, "ticket_items": n_tix, "ticket_sha": h_tix,
            "decision_records": len(ids), "decisions_sha": hashlib.sha256("\n".join(ids).encode()).hexdigest()[:16]}


def wait_queue_drained(sqs, seconds=240):
    quiet, end = 0, time.monotonic() + seconds
    while time.monotonic() < end:
        a = sqs.get_queue_attributes(QueueUrl=os.environ["Q"], AttributeNames=[
            "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        quiet = quiet + 1 if a["ApproximateNumberOfMessages"] == "0" and a["ApproximateNumberOfMessagesNotVisible"] == "0" else 0
        if quiet >= 3:
            return True
        time.sleep(5)
    return False


def outcomes(logs, run, since):
    """message -> count of decider log lines for THIS replay (correlation_id starts <run>-replay-). Insights lags: poll."""
    group = f"/aws/lambda/accelya-m8-{os.environ['L']}-refund-decider"
    query = (f"fields @timestamp, message, event_id | filter correlation_id like /^{re.escape(run)}-replay-/ "
             f"| stats count(*) as n by message")
    q = logs.start_query(logGroupName=group, startTime=int(since), endTime=int(time.time()) + 60, queryString=query)["queryId"]
    while True:
        r = logs.get_query_results(queryId=q)
        if r["status"] in ("Complete", "Failed", "Cancelled"):
            break
        time.sleep(2)
    found = {next(f["value"] for f in row if f["field"] == "message"): int(next(f["value"] for f in row if f["field"] == "n"))
             for row in r.get("results", [])}
    found.pop("batch.archived", None)       # step 5a (the archive write) happens for every message: not an outcome
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    ap.add_argument("--dry-run", action="store_true", help="list what would be replayed and send nothing")
    a = ap.parse_args()
    if not RUN_ID.match(a.run):
        sys.exit("run id: 3-30 letters, digits or hyphens")
    need("B", "Q", "IDEM", "TICKETS", "L")
    s3, sqs, ddb, logs = boto3.client("s3"), boto3.client("sqs"), boto3.client("dynamodb"), boto3.client("logs")

    events = original_events(s3, a.run)
    print(f"  archive: {len(events)} original events for run {a.run}")
    if not events:
        print("  nothing to replay: has Firehose delivered the archive yet (1-5 minutes after the run)?")
        return 2
    if a.dry_run:
        for eid in sorted(events):
            print(f"    would replay {eid}  group={events[eid].get('message_group_id', '')}")
        return 0

    before = fingerprint(s3, ddb)
    print("  before:", json.dumps(before))
    since = time.time() - 5
    for eid, rec in sorted(events.items()):
        pnr = rec.get("message_group_id") or json.loads(rec["body"])["pnr"]
        sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=rec["body"], MessageGroupId=pnr,
                         MessageDeduplicationId=str(uuid.uuid4()),
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": f"{a.run}-replay-{pnr}"}})
    print(f"  replay: {len(events)} events sent at {datetime.now(timezone.utc).strftime('%H:%M:%SZ')}")

    drained = wait_queue_drained(sqs)
    seen = {}
    end = time.monotonic() + 240
    while time.monotonic() < end:                       # judge only when ALL replayed events have an outcome
        seen = outcomes(logs, a.run, since)
        if sum(seen.values()) >= len(events):
            break
        time.sleep(15)
    time.sleep(90)                                       # Firehose buffer: anything wrongly emitted would land by now
    after = fingerprint(s3, ddb)
    print("  after: ", json.dumps(after))
    print("  decider outcomes for this replay:", json.dumps(seen, sort_keys=True))

    skipped = seen.get("refund.duplicate_skipped", 0)
    ok_outcomes = drained and skipped == len(events) and sum(seen.values()) == skipped
    same = before == after
    print(f"  queue drained: {drained}  |  duplicate_skipped {skipped}/{len(events)}  |  state unchanged: {same}")
    if not same:
        print("  differs:", {k: (before[k], after[k]) for k in before if before[k] != after[k]})
    print("VERDICT:", "IDEMPOTENT: every replayed event skipped, nothing downstream changed" if ok_outcomes and same else "NOT PROVEN: read the lines above")
    return 0 if ok_outcomes and same else 1


if __name__ == "__main__":
    sys.exit(main())
