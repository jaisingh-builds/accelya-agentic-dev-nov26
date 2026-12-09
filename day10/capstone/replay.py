#!/usr/bin/env python3
"""Capstone Lab 3 (R5): replay a run from the archive and prove the downstream state did not change.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/replay.py --run <id>-d10-001

  1 read      s3://$B/archive/ (gzip JSON lines, one per SQS record the decider received): this run's ORIGINAL
              deliveries (correlation_id <run>-<PNR>), one per event_id, body exactly as received
  2 before    fingerprint of the downstream state: idempotency table $IDEM, ticket table $TICKETS, decisions/ in $B
              (row/object counts + sha256 of the canonical, sorted content)
  3 replay    send each body again to the FIFO queue $Q: MessageGroupId = the PNR (per-PNR order kept), a NEW
              MessageDeduplicationId (else SQS drops it inside its 5-minute window), correlation_id
              <run>-replay-<HHMMSS>-<PNR> (a prefix you can filter on, still under <run>- for the reconciliation)
  4 outcomes  Logs Insights on the decider log group until EVERY replayed event has an outcome
              (expect refund.duplicate_skipped for all of them)
  5 after     wait for the Firehose buffer (60 s) to flush, fingerprint again, compare
Exit 0 = every replayed event duplicate_skipped AND after == before. Writes day10/runs/<run>-replay.json.
Prints identifiers and counts only: no event bodies.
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

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
ENV = ("B", "Q", "IDEM", "TICKETS", "LG")
OUTCOMES = ("refund.duplicate_skipped", "refund.reemitted", "refund.decided", "event.retrying", "event.dead_lettering")
FIREHOSE_FLUSH_S = 90                  # buffering interval 60 s + delivery margin


def need():
    missing = [n for n in ENV if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id> (estate deployed?)")


def gz_lines(s3, bucket, prefix):
    """Every JSON line of every (gzip) object under prefix, with the object key."""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            raw = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass                                       # not gzipped: read as is
            for line in raw.decode("utf-8").splitlines():
                if line.strip():
                    yield obj["Key"], line


# ---------- 1: the run's original events, from the archive ----------
def originals(s3, bucket, run):
    """One archived delivery per event_id of this run (not earlier replays), oldest first."""
    found = {}
    for _, line in gz_lines(s3, bucket, "archive/"):
        rec = json.loads(line)
        cid = rec.get("correlation_id") or ""
        if not cid.startswith(f"{run}-") or "-replay-" in cid:
            continue
        try:
            eid = json.loads(rec["body"])["event_id"]
        except (ValueError, KeyError, TypeError):
            continue                                       # an invalid body has no event to replay
        prev = found.get(eid)
        if prev is None or int(rec.get("sent_timestamp") or 0) < int(prev.get("sent_timestamp") or 0):
            found[eid] = rec
    return sorted(found.values(), key=lambda r: (int(r.get("sent_timestamp") or 0), r["message_id"]))


# ---------- 2 + 5: fingerprint of the downstream state ----------
def _scan(table):
    ddb, items, kw = boto3.client("dynamodb"), [], {}
    while True:
        page = ddb.scan(TableName=table, **kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _digest(lines):
    lines = sorted(lines)
    return {"count": len(lines), "sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]}


def fingerprint(s3):
    canon = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))  # noqa: E731
    return {"idempotency": _digest(canon(i) for i in _scan(os.environ["IDEM"])),
            "tickets": _digest(canon(i) for i in _scan(os.environ["TICKETS"])),
            "decisions": _digest(line for _, line in gz_lines(s3, os.environ["B"], "decisions/"))}


# ---------- 3: replay ----------
def replay(events, prefix):
    sqs, sent = boto3.client("sqs"), []
    for rec in events:
        body = rec["body"]
        ev = json.loads(body)
        cid = f"{prefix}-{ev['pnr']}"
        sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=body,
                         MessageGroupId=rec.get("message_group_id") or ev["pnr"],
                         MessageDeduplicationId=hashlib.sha256(f"{prefix}:{ev['event_id']}".encode()).hexdigest(),
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"event_id": ev["event_id"], "pnr": ev["pnr"], "correlation_id": cid})
    return sent


# ---------- 4: outcomes in the decider log ----------
def outcomes(prefix, since, timeout=600):
    logs = boto3.client("logs")
    q = (f"filter correlation_id like '{prefix}-' and message in {json.dumps(list(OUTCOMES))} "
         "| stats count(*) as n by event_id, message")
    end, rows = time.time() + timeout, []
    while time.time() < end:
        qid = logs.start_query(logGroupName=os.environ["LG"], startTime=since - 60, endTime=int(time.time()) + 60,
                               queryString=q)["queryId"]
        while True:
            r = logs.get_query_results(queryId=qid)
            if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
                break
            time.sleep(2)
        rows = [{f["field"]: f["value"] for f in row} for row in r.get("results", [])]
        yield rows
        time.sleep(20)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    a = ap.parse_args()
    need()
    s3 = boto3.client("s3")
    RUNS.mkdir(parents=True, exist_ok=True)

    events = originals(s3, os.environ["B"], a.run)
    if not events:
        sys.exit(f"no archived events for run {a.run} under s3://{os.environ['B']}/archive/ (Firehose flushes every 60 s)")
    print(f"  1 archive   {len(events)} original event(s) of {a.run}")

    before = fingerprint(s3)
    print("  2 before    " + "  ".join(f"{k} {v['count']} {v['sha256']}" for k, v in before.items()), flush=True)

    stamp = datetime.now(timezone.utc).strftime("%H%M%S")
    prefix = f"{a.run}-replay-{stamp}"
    since = int(time.time())
    sent = replay(events, prefix)
    print(f"  3 replay    {len(sent)} sent to the FIFO queue, correlation {prefix}-<PNR>", flush=True)

    want = {s["event_id"] for s in sent}
    seen = {}
    for rows in outcomes(prefix, since):
        seen = {}
        for r in rows:
            seen.setdefault(r["event_id"], []).append(r["message"])
        print(f"  4 outcomes  {len(want & set(seen))}/{len(want)} replayed events have an outcome", flush=True)
        if want <= set(seen):
            break
    missing = sorted(want - set(seen))
    counts = {}
    for msgs in seen.values():
        for m in msgs:
            counts[m] = counts.get(m, 0) + 1
    print("              " + (", ".join(f"{m}: {n}" for m, n in sorted(counts.items())) or "none")
          + (f"   NO OUTCOME: {missing}" if missing else ""))

    print(f"  5 after     waiting {FIREHOSE_FLUSH_S} s for the Firehose buffer to flush", flush=True)
    time.sleep(FIREHOSE_FLUSH_S)
    after = fingerprint(s3)
    print("              " + "  ".join(f"{k} {v['count']} {v['sha256']}" for k, v in after.items()))

    all_skipped = not missing and all(m == ["refund.duplicate_skipped"] for m in seen.values())
    unchanged = after == before
    verdict = "UNCHANGED" if unchanged and all_skipped else "CHANGED"
    (RUNS / f"{a.run}-replay.json").write_text(json.dumps({
        "run": a.run, "replay_prefix": prefix, "sent": sent, "outcomes": seen, "missing": missing,
        "before": before, "after": after, "verdict": verdict}, indent=1), encoding="utf-8")
    print(f"replay {prefix}: {len(sent)} sent, "
          f"{'all duplicate_skipped' if all_skipped else 'NOT all duplicate_skipped'}, "
          f"state {'== before' if unchanged else '!= before'} -> {verdict}   (day10/runs/{a.run}-replay.json)")
    return 0 if verdict == "UNCHANGED" else 1


if __name__ == "__main__":
    sys.exit(main())
