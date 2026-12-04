#!/usr/bin/env python3
"""Lab 3: fingerprint the DOWNSTREAM STATE of one capstone run, so a replay can be proven to change nothing.

    python3 day10/scripts/snapshot.py --run $L-d10-001 --save before      # before the replay
    python3 day10/scripts/snapshot.py --run $L-d10-001 --compare before --replay rp<id> --expect 6
                                                                          # after it: SAME or DIFFERENT, per part

The claim it tests: replaying THESE events into THIS state changes nothing downstream (idempotency). It is only
proven once every replayed event has an outcome, so --replay/--expect first counts this replay's outcomes in the
decider's log (correlation_id contains rp<id>) and gives no verdict until all of them are there. Fresh-state
determinism (same order, empty state, pinned versions -> same decisions) is a different claim: day10/tests.

Three parts, each read straight from where it lives, each reduced to a sha256 of its sorted JSON:
  idempotency   the refund-idempotency item of every event of the run (stored record, payload hash, emitted flag)
  tickets       the ticket-state item of every ticket of the run (state, version)
  decisions     every decision record of the run in s3://$B/decisions/ (today + yesterday): count and content
The run's event ids and tickets come from day10/runs/<run>/flow.json (written by capstone_flow.py).
Snapshots are kept in day10/runs/<run>/snapshot-<name>.json. Wait ~90 s after a replay before --compare:
Firehose buffers 60 s, so a decision that WAS emitted by the replay would show up only then.
"""
import argparse
import gzip
import time
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def items(table, key, values):
    ddb, out = boto3.client("dynamodb"), {}
    for v in sorted(set(values)):
        out[v] = ddb.get_item(TableName=table, Key={key: {"S": v}}, ConsistentRead=True).get("Item")
    return out


def decisions(run):
    s3, out = boto3.client("s3"), []
    today = datetime.now(timezone.utc).date()
    for day in (today - timedelta(days=1), today):
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=os.environ["B"], Prefix=f"decisions/ingest_dt={day}/"):
            for obj in page.get("Contents", []):
                data = s3.get_object(Bucket=os.environ["B"], Key=obj["Key"])["Body"].read()
                text = gzip.decompress(data).decode() if data[:2] == b"\x1f\x8b" else data.decode()
                for line in text.splitlines():
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    if str(rec.get("correlation_id", "")).startswith(run):
                        out.append(rec)
    return sorted(out, key=lambda r: (r.get("decision_id", ""), json.dumps(r, sort_keys=True)))


def replay_outcomes(tag):
    """Outcomes of ONE replay in the decider's log: {message: count} for lines whose correlation_id contains tag."""
    logs = boto3.client("logs")
    q = (f"filter correlation_id like '{tag}' and message like /^refund\\.|^event\\./ "
         "| stats count(*) as n by message")
    now = int(time.time())
    qid = logs.start_query(logGroupName=os.environ["LG"], startTime=now - 1800, endTime=now, queryString=q)["queryId"]
    while True:
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(1)
    return {dict((c["field"], c["value"]) for c in row)["message"]: int(dict((c["field"], c["value"]) for c in row)["n"])
            for row in r.get("results", [])}


def take(run):
    flow = json.loads((ROOT / "day10" / "runs" / run / "flow.json").read_text())
    idem = items(os.environ["IDEM"], "event_id", [e["event_id"] for e in flow["events"]])
    tick = items(os.environ["TICKETS"], "ticket_number", [e["ticket_number"] for e in flow["events"]])
    dec = decisions(run)
    return {"run": run, "taken_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "idempotency": {"count": sum(v is not None for v in idem.values()), "sha256": sha(idem)},
            "tickets": {"count": sum(v is not None for v in tick.values()),
                        "states": sorted(f"{k}={v['state']['S']} v{v['version']['N']}" for k, v in tick.items() if v),
                        "sha256": sha(tick)},
            "decisions": {"count": len(dec), "distinct_decision_ids": len({r.get("decision_id") for r in dec}),
                          "sha256": sha(dec)}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--save")
    g.add_argument("--compare")
    ap.add_argument("--replay", help="the replay id replay.py printed (rp<timestamp>)")
    ap.add_argument("--expect", type=int, help="how many events that replay sent")
    a = ap.parse_args()
    for n in ("B", "IDEM", "TICKETS"):
        if not os.environ.get(n):
            sys.exit(f"{n} not set: source day10/scripts/env.sh <your-id> first")
    if a.compare and a.replay:
        seen = replay_outcomes(a.replay)
        done = sum(seen.values())
        print(f"  replay {a.replay}: " + (", ".join(f"{k} {v}" for k, v in sorted(seen.items())) or "no outcome yet"))
        if a.expect and done < a.expect:
            print(f"NOT YET: {done} of {a.expect} replayed events have an outcome in the log. Wait a minute, run it again.")
            return 2
        others = {k: v for k, v in seen.items() if k != "refund.duplicate_skipped"}
        if others:
            print(f"  the replay produced more than duplicate_skipped: {others}: find out why before trusting the hashes")
    now = take(a.run)
    for part in ("idempotency", "tickets", "decisions"):
        p = now[part]
        print(f"  {part:<12} count {p['count']:<3} sha256 {p['sha256'][:16]}")
    print("  tickets     " + "  ".join(now["tickets"]["states"]))
    folder = ROOT / "day10" / "runs" / a.run
    if a.save:
        (folder / f"snapshot-{a.save}.json").write_text(json.dumps(now, indent=1))
        print(f"saved day10/runs/{a.run}/snapshot-{a.save}.json")
        return 0
    old = json.loads((folder / f"snapshot-{a.compare}.json").read_text())
    same = True
    for part in ("idempotency", "tickets", "decisions"):
        ok = old[part]["sha256"] == now[part]["sha256"]
        same &= ok
        print(f"  {part:<12} {'SAME' if ok else 'DIFFERENT'}  ({old[part]['count']} -> {now[part]['count']})")
    print(f"downstream state of {a.run}: " + ("UNCHANGED since " + old["taken_at"] if same else "CHANGED: find out why"))
    return 0 if same else 1


if __name__ == "__main__":
    sys.exit(main())
