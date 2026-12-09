#!/usr/bin/env python3
"""Capstone Lab 3 (R5): replay a run from the archive and prove the downstream state did not change.

    python day10/capstone/replay.py --run $L-d10-001                 # replay id <run>-rp1
    python day10/capstone/replay.py --run $L-d10-001 --replay rp2    # a second replay: new dedup ids again

1. BEFORE  fingerprint the downstream state: idempotency table ($IDEM), ticket-state table ($TICKETS) and the
           decisions/ zone in $B (every item / object, hashed), plus this run's own rows of each.
2. READ    the run's ORIGINAL events from s3://$B/archive/ (gzip JSON lines written by Firehose):
           correlation_id = <run>-<PNR>, one per event_id (earlier replays are left out).
3. SEND    each body exactly as archived to the FIFO queue $Q: MessageGroupId = PNR,
           a NEW MessageDeduplicationId (<replay>-<event_id>), correlation_id <run>-<replay>-<PNR>.
4. WAIT    until EVERY replayed event has an outcome in the decider log ($LG) for its correlation id.
5. AFTER   wait for the Firehose buffer (decisions/ is written up to 60 s late), fingerprint again, compare.

Verdict UNCHANGED only if every outcome is refund.duplicate_skipped AND all three fingerprints are equal.
Writes day10/runs/<run>-<replay>.json (git-ignored). Logs identifiers and counts only.
"""
import argparse
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
OUTCOMES = {"refund.duplicate_skipped", "refund.decided", "refund.reemitted", "refund.conflict",
            "event.rejected", "event.dead_lettering"}
FIREHOSE_BUFFER_S = 90                           # BufferingHints 60 s + margin


def say(msg):
    print(f"{datetime.now(timezone.utc):%H:%M:%S}Z  {msg}", flush=True)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]


# ---------------------------------------------------------------- fingerprints
def scan_all(ddb, table):
    items, kw = [], {}
    while True:
        page = ddb.scan(TableName=table, ConsistentRead=True, **kw)
        items += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return items
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def list_keys(s3, bucket, prefix):
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        out += [(o["Key"], o["ETag"], o["Size"]) for o in page.get("Contents", [])]
    return sorted(out)


def read_lines(s3, bucket, key):
    raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]


def fingerprint(ddb, s3, env, run_events, run_tickets):
    idem = scan_all(ddb, env["IDEM"])
    tickets = scan_all(ddb, env["TICKETS"])
    dec_keys = list_keys(s3, env["B"], "decisions/")
    # this run's own decision records (only the objects that hold them are read)
    run_dec = []
    for key, _, _ in dec_keys:
        run_dec += [rec for rec in read_lines(s3, env["B"], key) if rec.get("event_id") in run_events]
    key_of = lambda i: sha(i)                                                    # noqa: E731
    run_idem = [i for i in idem if i["event_id"]["S"] in run_events]
    run_tix = [i for i in tickets if i["ticket_number"]["S"] in run_tickets]
    return {
        "idempotency": {"items": len(idem), "sha": sha(sorted(map(key_of, idem))),
                        "run_items": len(run_idem), "run_sha": sha(sorted(map(key_of, run_idem)))},
        "tickets": {"items": len(tickets), "sha": sha(sorted(map(key_of, tickets))),
                    "run_items": len(run_tix), "run_sha": sha(sorted(map(key_of, run_tix)))},
        "decisions": {"objects": len(dec_keys), "sha": sha(dec_keys),
                      "run_records": len(run_dec), "run_sha": sha(sorted(map(key_of, run_dec)))},
    }


def show(label, fp):
    say(f"{label}: idempotency {fp['idempotency']['items']} items ({fp['idempotency']['run_items']} this run) "
        f"sha {fp['idempotency']['sha']} | tickets {fp['tickets']['items']} ({fp['tickets']['run_items']}) "
        f"sha {fp['tickets']['sha']} | decisions/ {fp['decisions']['objects']} objects, "
        f"{fp['decisions']['run_records']} records this run, sha {fp['decisions']['sha']}/{fp['decisions']['run_sha']}")


# ---------------------------------------------------------------- archive
def archived_events(s3, bucket, run, days):
    """The run's ORIGINAL events: correlation_id == <run>-<PNR> (a PNR is 6 chars, so replays <run>-rpN-<PNR> and
    batch/job ids are excluded). One per event_id: the first one archived."""
    today = datetime.now(timezone.utc).date()
    found = {}
    for d in range(days, -1, -1):
        prefix = f"archive/ingest_dt={(today - timedelta(days=d)).isoformat()}/"
        for key, _, _ in list_keys(s3, bucket, prefix):
            for rec in read_lines(s3, bucket, key):
                cid = rec.get("correlation_id") or ""
                if not cid.startswith(run + "-") or len(cid) != len(run) + 7:
                    continue
                try:
                    eid = json.loads(rec["body"])["event_id"]
                except (ValueError, KeyError, TypeError):
                    continue
                found.setdefault(eid, rec)
    return found


# ---------------------------------------------------------------- outcomes
def outcomes(logs, group, prefix, since_ms):
    """Latest outcome line per correlation id that starts with prefix."""
    out, kw = {}, {}
    while True:
        page = logs.filter_log_events(logGroupName=group, startTime=since_ms, filterPattern=f'"{prefix}"', **kw)
        for e in page.get("events", []):
            try:
                line = json.loads(e["message"])
            except ValueError:
                continue
            cid, msg = line.get("correlation_id", ""), line.get("message")
            if cid.startswith(prefix) and msg in OUTCOMES:
                out[cid] = msg
        if not page.get("nextToken"):
            return out
        kw["nextToken"] = page["nextToken"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    ap.add_argument("--replay", default="rp1", help="replay id (letters/digits), part of the correlation id")
    ap.add_argument("--days", type=int, default=2, help="archive days to read back (default 2)")
    ap.add_argument("--timeout", type=int, default=600, help="seconds to wait for every outcome")
    a = ap.parse_args()
    if not a.replay.isalnum():
        sys.exit("--replay: letters and digits only")

    env = {k: os.environ.get(k, "") for k in ("B", "Q", "IDEM", "TICKETS", "LG")}
    # Git Bash rewrites /aws/lambda/... in the environment to C:/Program Files/Git/aws/lambda/...: undo it
    if "/aws/lambda/" in env["LG"]:
        env["LG"] = env["LG"][env["LG"].index("/aws/lambda/"):]
    missing = [k for k, v in env.items() if not v or v == "None"]
    if missing:
        print(f"not set: {', '.join(missing)}  ->  source day10/scripts/env.sh <your-id>")
        return 2
    s3, sqs, ddb, logs = boto3.client("s3"), boto3.client("sqs"), boto3.client("dynamodb"), boto3.client("logs")

    # 2 first: the before-fingerprint needs to know which event ids are this run's
    events = archived_events(s3, env["B"], a.run, a.days)
    if not events:
        sys.exit(f"no archived events for run {a.run} under s3://{env['B']}/archive/ (last {a.days} days)")
    tickets = {json.loads(r["body"])["ticket_number"] for r in events.values()}
    say(f"archive: {len(events)} original events of run {a.run}")

    before = fingerprint(ddb, s3, env, set(events), tickets)
    show("BEFORE", before)

    # 3. send
    prefix = f"{a.run}-{a.replay}-"
    since_ms = int(time.time() * 1000) - 5000
    sent = []
    for eid, rec in sorted(events.items()):
        body = rec["body"]
        pnr = json.loads(body)["pnr"]
        cid = f"{prefix}{pnr}"
        sqs.send_message(QueueUrl=env["Q"], MessageBody=body, MessageGroupId=pnr,
                         MessageDeduplicationId=f"{a.replay}-{eid}"[:128],
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"event_id": eid, "pnr": pnr, "correlation_id": cid})
        say(f"sent {eid}  group={pnr}  dedup={a.replay}-{eid}  correlation_id={cid}")

    # 4. wait for EVERY outcome
    want = {s["correlation_id"] for s in sent}
    deadline, got = time.monotonic() + a.timeout, {}
    while time.monotonic() < deadline:
        got = outcomes(logs, env["LG"], prefix, since_ms)
        if want <= set(got):
            break
        say(f"waiting: {len(set(got) & want)}/{len(want)} outcomes")
        time.sleep(15)
    for s in sent:
        s["outcome"] = got.get(s["correlation_id"], "NO_OUTCOME")
    tally = {}
    for s in sent:
        tally[s["outcome"]] = tally.get(s["outcome"], 0) + 1
    say("outcomes: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())))

    # 5. after
    say(f"waiting {FIREHOSE_BUFFER_S}s for the Firehose buffer before the AFTER fingerprint")
    time.sleep(FIREHOSE_BUFFER_S)
    after = fingerprint(ddb, s3, env, set(events), tickets)
    show("AFTER ", after)

    same = {k: before[k] == after[k] for k in before}
    all_dup = all(s["outcome"] == "refund.duplicate_skipped" for s in sent)
    verdict = "UNCHANGED" if all(same.values()) and all_dup else "CHANGED"
    say("compare: " + ", ".join(f"{k} {'same' if v else 'DIFFERENT'}" for k, v in same.items())
        + f" | every outcome duplicate_skipped: {all_dup}")
    say(f"VERDICT: {verdict}")

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{a.run}-{a.replay}.json"
    out.write_text(json.dumps({"run": a.run, "replay": a.replay, "sent": sent, "before": before, "after": after,
                               "same": same, "verdict": verdict}, indent=1) + "\n")
    say(f"-> day10/runs/{out.name}   trace: python day9/scripts/insights.py trace 30 --run {prefix.rstrip('-')}")
    return 0 if verdict == "UNCHANGED" else 1


if __name__ == "__main__":
    sys.exit(main())
