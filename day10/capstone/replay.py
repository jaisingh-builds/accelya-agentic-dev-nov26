#!/usr/bin/env python3
"""Capstone Lab 3 (R5): replay a run from the archive and prove the downstream state did not change.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/replay.py --run <id>-d10-001 [--date YYYY-MM-DD]

  1 read      s3://$B/archive/ingest_dt=<run date>/ and the next day ONLY (gzip JSON lines, one per SQS record the
              decider received): this run's ORIGINAL deliveries (correlation_id <run>-<PNR>), one per event_id, body
              exactly as received. The run date comes from day10/runs/<run>.json (capstone_flow.py) or --date.
  2 before    fingerprint of THIS run's downstream state only: its event_ids in $IDEM, its ticket_numbers in
              $TICKETS, its decision records under decisions/ (run date, next day, today) - count + sha256 of the
              canonical, sorted content. Other traffic during the replay can't change it; no full-table scans.
  3 replay    in (pnr, cancellation_timestamp, event_id) order, send each body again to the FIFO queue $Q:
              MessageGroupId = the PNR (per-PNR order kept), a NEW MessageDeduplicationId rp-<replay run>-<event_id>
              (REFERENCE_ARCHITECTURE hop 10; else SQS drops it inside its 5-minute window), correlation_id
              <run>-replay-<HHMMSS>-<PNR> (a prefix you can filter on, still under <run>- for the reconciliation)
  4 outcomes  Logs Insights on the decider log group until EVERY replayed event has an outcome
              (expect refund.duplicate_skipped for all of them)
  5 after     wait for the Firehose buffer (60 s) to flush, fingerprint again, compare
Exit 0 = every replayed event duplicate_skipped AND after == before. Writes day10/runs/<run>-replay.json and one
JSON line per step to day10/runs/<run>.jsonl. Prints identifiers and counts only: no event bodies.
Reads are bounded by the run (its partitions and keys), not by the history: a replay costs the same on day 1 and day 300.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
ENV = ("B", "Q", "IDEM", "TICKETS", "LG")
OUTCOMES = ("refund.duplicate_skipped", "refund.reemitted", "refund.decided", "event.retrying", "event.dead_lettering")
FIREHOSE_FLUSH_S = 90                  # buffering interval 60 s + delivery margin
BATCH_GET_MAX = 100                    # DynamoDB BatchGetItem limit per call


def need():
    missing = [n for n in ENV if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id> (estate deployed?)")


def journal(run, step, correlation_id, status, **counts):
    line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "run": run, "step": step,
            "correlation_id": correlation_id, "status": status, **counts}
    with (RUNS / f"{run}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line, separators=(",", ":")) + "\n")


def run_date(run, given):
    if given:
        return date.fromisoformat(given)
    rec = RUNS / f"{run}.json"
    if not rec.exists():
        sys.exit(f"no day10/runs/{run}.json: pass --date YYYY-MM-DD (the day the run's events were sent)")
    d = json.loads(rec.read_text())
    return date.fromisoformat((d.get("sent_at") or d["business_date"])[:10])


def partitions(prefix, days):
    return [f"{prefix}ingest_dt={d.isoformat()}/" for d in sorted(set(days))]


def gz_lines(s3, bucket, prefixes):
    """Every JSON line of every (gzip) object under the given prefixes only."""
    for prefix in prefixes:
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                raw = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
                try:
                    raw = gzip.decompress(raw)
                except OSError:
                    pass                                   # not gzipped: read as is
                for line in raw.decode("utf-8").splitlines():
                    if line.strip():
                        yield line


# ---------- 1: the run's original events, from ITS archive partitions ----------
def originals(s3, bucket, run, day):
    """One archived delivery per event_id of this run (not earlier replays), oldest first."""
    found = {}
    for line in gz_lines(s3, bucket, partitions("archive/", [day, day + timedelta(days=1)])):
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
    # REFERENCE_ARCHITECTURE hop 10: sort by (pnr, cancellation_timestamp, event_id) = business time, the same order
    # decide() uses for R-STALE, then send sequentially per PNR. Not SQS arrival order.
    def order(r):
        ev = json.loads(r["body"])
        return ev.get("pnr", ""), ev.get("cancellation_timestamp", ""), ev["event_id"]
    return sorted(found.values(), key=order)


# ---------- 2 + 5: fingerprint of THIS run's downstream state ----------
def _get_items(table, key, values):
    ddb, items = boto3.client("dynamodb"), []
    values = sorted(set(values))
    for i in range(0, len(values), BATCH_GET_MAX):
        req = {table: {"Keys": [{key: {"S": v}} for v in values[i:i + BATCH_GET_MAX]], "ConsistentRead": True}}
        while req:
            r = ddb.batch_get_item(RequestItems=req)
            items += r["Responses"].get(table, [])
            req = r.get("UnprocessedKeys") or None
    return items


def _digest(lines):
    lines = sorted(lines)
    return {"count": len(lines), "sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]}


def fingerprint(s3, event_ids, tickets, decision_days):
    canon = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))  # noqa: E731
    ids = set(event_ids)
    decided = (line for line in gz_lines(s3, os.environ["B"], partitions("decisions/", decision_days))
               if json.loads(line).get("event_id") in ids)
    return {"idempotency": _digest(canon(i) for i in _get_items(os.environ["IDEM"], "event_id", event_ids)),
            "tickets": _digest(canon(i) for i in _get_items(os.environ["TICKETS"], "ticket_number", tickets)),
            "decisions": _digest(decided)}


# ---------- 3: replay ----------
def dedup_id(replay_run, event_id):
    """REFERENCE_ARCHITECTURE hop 10: rp-<run_id>-<event_id>. New per replay run (SQS would drop a repeat inside its
    5-minute window), readable in the console. SQS allows 128 characters: event_id <= 40, so the run part is capped."""
    return f"rp-{replay_run[:80]}-{event_id}"


def replay(events, prefix):
    sqs, sent = boto3.client("sqs"), []
    for rec in events:
        body = rec["body"]
        ev = json.loads(body)
        cid = f"{prefix}-{ev['pnr']}"
        sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=body,
                         MessageGroupId=rec.get("message_group_id") or ev["pnr"],
                         MessageDeduplicationId=dedup_id(prefix, ev["event_id"]),
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"event_id": ev["event_id"], "pnr": ev["pnr"], "ticket_number": ev["ticket_number"],
                     "correlation_id": cid})
    return sent


# ---------- 4: outcomes in the decider log ----------
def outcomes(prefix, since, timeout=600):
    logs = boto3.client("logs")
    q = (f"filter correlation_id like '{prefix}-' and message in {json.dumps(list(OUTCOMES))} "
         "| stats count(*) as n by event_id, message")
    end = time.time() + timeout
    while time.time() < end:
        qid = logs.start_query(logGroupName=os.environ["LG"], startTime=since - 60, endTime=int(time.time()) + 60,
                               queryString=q)["queryId"]
        while True:
            r = logs.get_query_results(queryId=qid)
            if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
                break
            time.sleep(2)
        yield [{f["field"]: f["value"] for f in row} for row in r.get("results", [])]
        time.sleep(20)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    ap.add_argument("--date", help="the day the run's events were sent (default: from day10/runs/<run>.json)")
    a = ap.parse_args()
    need()
    s3 = boto3.client("s3")
    RUNS.mkdir(parents=True, exist_ok=True)
    day = run_date(a.run, a.date)

    events = originals(s3, os.environ["B"], a.run, day)
    if not events:
        sys.exit(f"no archived events for run {a.run} under s3://{os.environ['B']}/archive/ingest_dt={day}/ "
                 "(Firehose flushes every 60 s; wrong --date?)")
    bodies = [json.loads(r["body"]) for r in events]
    event_ids, tickets = [b["event_id"] for b in bodies], [b["ticket_number"] for b in bodies]
    decision_days = [day, day + timedelta(days=1), datetime.now(timezone.utc).date()]
    print(f"  1 archive   {len(events)} original event(s) of {a.run} (archive/ingest_dt={day} + next day)")
    journal(a.run, "replay_read", f"{a.run}-replay", "read", events=len(events))

    before = fingerprint(s3, event_ids, tickets, decision_days)
    print("  2 before    " + "  ".join(f"{k} {v['count']} {v['sha256']}" for k, v in before.items()), flush=True)
    journal(a.run, "replay_before", f"{a.run}-replay", "fingerprinted",
            **{f"{k}_count": v["count"] for k, v in before.items()})

    stamp = datetime.now(timezone.utc).strftime("%H%M%S")
    prefix = f"{a.run}-replay-{stamp}"
    since = int(time.time())
    sent = replay(events, prefix)
    print(f"  3 replay    {len(sent)} sent to the FIFO queue, correlation {prefix}-<PNR>", flush=True)
    journal(a.run, "replay_sent", prefix, "sent", events=len(sent))

    want, seen = {s["event_id"] for s in sent}, {}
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
    journal(a.run, "replay_outcomes", prefix, "complete" if not missing else "incomplete",
            **{m.replace(".", "_"): n for m, n in counts.items()}, missing=len(missing))

    print(f"  5 after     waiting {FIREHOSE_FLUSH_S} s for the Firehose buffer to flush", flush=True)
    time.sleep(FIREHOSE_FLUSH_S)
    after = fingerprint(s3, event_ids, tickets, decision_days)
    print("              " + "  ".join(f"{k} {v['count']} {v['sha256']}" for k, v in after.items()))

    all_skipped = not missing and all(m == ["refund.duplicate_skipped"] for m in seen.values())
    unchanged = after == before
    verdict = "UNCHANGED" if unchanged and all_skipped else "CHANGED"
    journal(a.run, "replay_verdict", prefix, verdict, all_skipped=all_skipped, state_unchanged=unchanged)
    (RUNS / f"{a.run}-replay.json").write_text(json.dumps({
        "run": a.run, "run_date": day.isoformat(), "replay_prefix": prefix, "sent": sent, "outcomes": seen,
        "missing": missing, "before": before, "after": after, "verdict": verdict}, indent=1), encoding="utf-8")
    print(f"replay {prefix}: {len(sent)} sent, "
          f"{'all duplicate_skipped' if all_skipped else 'NOT all duplicate_skipped'}, "
          f"state {'== before' if unchanged else '!= before'} -> {verdict}   (day10/runs/{a.run}-replay.json)")
    return 0 if verdict == "UNCHANGED" else 1


if __name__ == "__main__":
    sys.exit(main())
