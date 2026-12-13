#!/usr/bin/env python3
"""Lab 3 (R5): replay a run's cancellations from the S3 archive and prove nothing downstream changed.

    source day10/scripts/env.sh $L
    python3 day10/capstone/replay.py --run $L-d10-001            # sends, waits, proves
    python3 day10/capstone/replay.py --run $L-d10-001 --check    # gates only (steps 0-2): sends nothing

Design: day10/design/m10-plan-rohitb.md section 3.3. Reads originals from s3://$B/archive/, sends the SAME body to $Q
with group = PNR, a NEW dedup id rp-<replay_id>-<event_id> and correlation id <replay_id>-<PNR>, where replay_id =
<run>-rp<k>. Verdict UNCHANGED only if every event has exactly one refund.duplicate_skipped AND the IDEM items, the
TICKETS items and the decisions/ listing are byte-identical before and after. Prints ids, counts and hashes only.

Exit: 0 UNCHANGED | 1 AWS error | 2 arguments/environment | 3 refused before sending (a gate failed) | 4 CHANGED or INCOMPLETE.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3
from botocore.exceptions import BotoCoreError, ClientError

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
RUN_RE = re.compile(r"^[a-z0-9]+-d10-[0-9]{3}$")
OUTCOMES = ("refund.duplicate_skipped", "refund.reemitted", "refund.decided", "refund.conflict",
            "event.dead_lettering", "event.rejected")
INSIGHTS_WAIT_S, POLL_S, SETTLE_S = 480, 20, 90


class Refused(Exception):
    """A gate failed or the archive is not usable: exit 3, nothing sent."""


# ---------- pure helpers ----------
def is_original(run, cid):
    return bool(re.fullmatch(rf"{re.escape(run)}-[A-Z0-9]{{6}}", cid or ""))


def is_replay(run, cid):
    return bool(re.fullmatch(rf"{re.escape(run)}-rp[0-9]+-[A-Z0-9]{{6}}", cid or ""))


def parse_lines(raw):
    """GZIP (or plain) bytes of JSON lines -> list of dicts. A bad line aborts: it is not skipped."""
    try:
        text = gzip.decompress(raw).decode()
    except OSError:
        text = raw.decode()
    out = []
    for ln in text.splitlines():
        if not ln.strip():
            continue
        try:
            out.append(json.loads(ln))
        except ValueError as e:
            raise Refused("an archive line is not valid JSON") from e
    return out


def originals(run, lines):
    """{event_id: row} of this run's ORIGINAL events. Earliest row by sent_timestamp wins; body kept verbatim.
    Two different bodies for one event_id: refuse (the original run already had a conflict)."""
    best, bodies = {}, {}
    for ln in lines:
        try:
            row = json.loads(ln) if isinstance(ln, str) else ln
        except ValueError as e:
            raise Refused("an archive line is not valid JSON") from e
        if not is_original(run, row.get("correlation_id")):
            continue
        try:
            eid = json.loads(row["body"])["event_id"]
        except (ValueError, KeyError, TypeError) as e:
            raise Refused("an original archive row has no readable event_id") from e
        bodies.setdefault(eid, set()).add(payload_sha256(json.loads(row["body"])))
        if len(bodies[eid]) > 1:
            raise Refused(f"two different bodies for {eid} in the archive")
        if eid not in best or int(row["sent_timestamp"]) < int(best[eid]["sent_timestamp"]):
            best[eid] = row
    return {eid: {"body": r["body"], "message_id": r["message_id"], "sent_timestamp": r["sent_timestamp"],
                  "event": json.loads(r["body"])} for eid, r in best.items()}


def sort_events(events):
    return sorted(events, key=lambda e: (e["pnr"], e["cancellation_timestamp"], e["event_id"]))


def payload_sha256(event):
    """The decider's own formula (handler.py payload_sha256)."""
    return hashlib.sha256(json.dumps(event, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def send_params(replay_id, event_id, pnr, body):
    return {"MessageBody": body, "MessageGroupId": pnr, "MessageDeduplicationId": f"rp-{replay_id}-{event_id}",
            "MessageAttributes": {"correlation_id": {"DataType": "String", "StringValue": f"{replay_id}-{pnr}"}}}


def item_digest(item):
    """sha256 of the canonical low-level DynamoDB item (typed JSON: no float/Decimal conversion)."""
    if item is None:
        return "ABSENT"
    return hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def diff(before, after):
    out = [f"count:{t}" for t in ("idem", "tickets")
           if before.get("counts", {}).get(t) != after.get("counts", {}).get(t)]
    for table in ("idem", "tickets"):
        for k in sorted(set(before[table]) | set(after[table])):
            if before[table].get(k) != after[table].get(k):
                out.append(f"{table}:{k}")
    for part in ("decisions", "errors"):
        for k in sorted(set(before[part]) ^ set(after[part])):
            out.append(f"{part}:{k}")
    return out


def verdict(event_ids, outcomes, differences):
    """outcomes: {event_id: {message: count}}."""
    if any(set(outcomes.get(e, {})) != {"refund.duplicate_skipped"} or outcomes[e]["refund.duplicate_skipped"] != 1
           for e in event_ids if e in outcomes):
        return "CHANGED"
    if differences:
        return "CHANGED"
    if any(e not in outcomes for e in event_ids):
        return "INCOMPLETE"
    return "UNCHANGED"


# ---------- AWS ----------
def need_env(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"{', '.join(missing)} not set: source day10/scripts/env.sh <id>")
        sys.exit(2)


def read_archive(s3, run, days):
    lines = []
    for d in days:
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=os.environ["B"], Prefix=f"archive/ingest_dt={d}/"):
            for obj in page.get("Contents", []):
                lines += parse_lines(s3.get_object(Bucket=os.environ["B"], Key=obj["Key"])["Body"].read())
    return originals(run, lines)


def last_days(n=3):
    now = datetime.now(timezone.utc)
    return [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(n)]


def queue_depth(sqs, url):
    a = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages",
                                                                "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
    return int(a["ApproximateNumberOfMessages"]) + int(a["ApproximateNumberOfMessagesNotVisible"])


def ddb_get(ddb, table, keyname, key):
    return ddb.get_item(TableName=table, Key={keyname: {"S": key}}, ConsistentRead=True).get("Item")


def list_keys(s3, prefix):
    out = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=os.environ["B"], Prefix=prefix):
        out += [f"{o['Key']}|{o['ETag']}|{o['Size']}" for o in page.get("Contents", [])]
    return sorted(out)


def table_count(ddb, table):
    """Whole-table item count (consistent Scan, Select=COUNT): catches a write under a key we did not fingerprint.
    shortcut: a full scan, fine for a lab table; in production use the per-key digests only."""
    n, kw = 0, {}
    while True:
        page = ddb.scan(TableName=table, Select="COUNT", ConsistentRead=True, **kw)
        n += page["Count"]
        if "LastEvaluatedKey" not in page:
            return n
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def fingerprint(s3, ddb, events, days):
    return {"counts": {"idem": table_count(ddb, os.environ["IDEM"]), "tickets": table_count(ddb, os.environ["TICKETS"])},
            "idem": {e: item_digest(ddb_get(ddb, os.environ["IDEM"], "event_id", e)) for e in events},
            "tickets": {ev["ticket_number"]: item_digest(ddb_get(ddb, os.environ["TICKETS"], "ticket_number", ev["ticket_number"]))
                        for ev in events.values()},
            "decisions": [k for d in days for k in list_keys(s3, f"decisions/ingest_dt={d}/")],
            "errors": list_keys(s3, "firehose-errors/decisions/")}


def gates(s3, ddb, sqs, state, found):
    """G0-G4. Returns a list of failures (empty = go)."""
    bad = []
    want = {ev["event_id"] for ev in state["events"].values()}
    if state["http"] and any(c != 200 for c in state["http"].values()):
        bad.append("G0 state file has events without HTTP 200")
    if set(found) != want:
        bad.append(f"G0 archive has {len(found)} originals, state file expects {len(want)}")
    if queue_depth(sqs, os.environ["Q"]) or queue_depth(sqs, os.environ["DLQ"]):
        bad.append("G1 a queue is not empty")
    for eid, row in found.items():
        item = ddb_get(ddb, os.environ["IDEM"], "event_id", eid)
        if item is None or item.get("emitted", {}).get("BOOL") is not True:
            bad.append(f"G2 {eid} has no emitted=true idempotency item")
        elif item["payload_sha256"]["S"] != payload_sha256(row["event"]):
            bad.append(f"G4 {eid} archived body hash differs from the stored payload_sha256")
    return bad


def decided_ids(s3, days):
    ids = set()
    for d in days:
        for k in list_keys(s3, f"decisions/ingest_dt={d}/"):
            raw = s3.get_object(Bucket=os.environ["B"], Key=k.split("|")[0])["Body"].read()
            for rec in parse_lines(raw):
                if rec.get("decision_id"):
                    ids.add(rec["decision_id"])
    return ids


def reserve(run):
    RUNS.mkdir(parents=True, exist_ok=True)
    ks = [int(m.group(1)) for p in RUNS.glob(f"{run}-rp*.lock") if (m := re.search(r"-rp([0-9]+)\.lock$", p.name))]
    k = max(ks, default=0) + 1
    while True:
        try:
            (RUNS / f"{run}-rp{k}.lock").open("x").close()
            return f"{run}-rp{k}"
        except FileExistsError:
            k += 1


def insights_outcomes(logs, group, replay_id, start, end):
    """{event_id: {message: n}} from the decider log group for this replay's correlation ids."""
    q = ("fields message, event_id | filter correlation_id like '" + replay_id + "-' and message in "
         + str(list(OUTCOMES)) + " | stats count(*) as n by event_id, message")
    qid = logs.start_query(logGroupName=group, startTime=int(start), endTime=int(end), queryString=q, limit=1000)["queryId"]
    while True:
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(2)
    out = {}
    for row in r.get("results", []):
        f = {c["field"]: c["value"] for c in row}
        out.setdefault(f.get("event_id", "<none>"), {})[f.get("message", "?")] = int(f.get("n", "0"))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--check", action="store_true", help="gates only: send nothing")
    a = ap.parse_args(argv)
    if not RUN_RE.match(a.run) or len(a.run) > 29:
        print("run id must look like <id>-d10-NNN")
        return 2
    sf = RUNS / f"{a.run}.json"
    if not sf.exists():
        print(f"no state file {sf.name}: capstone_flow.py never ran this run here")
        return 2
    state = json.loads(sf.read_text())
    need_env("B", "Q", "DLQ", "IDEM", "TICKETS", "LG")
    if not os.environ["LG"].startswith("/aws/"):
        print("LG is not a log group name (Git Bash rewrote it?): export MSYS2_ENV_CONV_EXCL='LG;LG4;LG5', re-source env.sh")
        return 2
    s3, ddb, sqs, logs = boto3.client("s3"), boto3.client("dynamodb"), boto3.client("sqs"), boto3.client("logs")
    try:
        days = last_days()
        found = read_archive(s3, a.run, days)
        bad = gates(s3, ddb, sqs, state, found)
        if any(b.startswith("G0 archive") for b in bad) and not a.check:
            print("  gate G0 archive set differs: waiting 90 s for Firehose, reading once more")
            time.sleep(90)
            found = read_archive(s3, a.run, days)
            bad = gates(s3, ddb, sqs, state, found)
        missing = sorted(set(ev["event_id"] for ev in state["events"].values()) - decided_ids(s3, days))
        if missing:
            bad.append(f"G3 {len(missing)} events not yet in decisions/ (Firehose has not flushed)")
        print(f"  gates      {'FAILED' if bad else 'OK'}: " + ("; ".join(bad) if bad else "G0-G4 passed"))
        if bad:
            return 3
        if a.check:
            return 0
        events = sort_events([r["event"] for r in found.values()])
        by_id = {e["event_id"]: e for e in events}
        rid = reserve(a.run)
        before = fingerprint(s3, ddb, by_id, sorted(set(days)))
        (RUNS / f"{rid}.before.json").write_text(json.dumps(before, indent=1, sort_keys=True))
        start = time.time() - 60
        sent = []
        for ev in events:
            p = send_params(rid, ev["event_id"], ev["pnr"], found[ev["event_id"]]["body"])
            try:
                r = sqs.send_message(QueueUrl=os.environ["Q"], **p)
            except (ClientError, BotoCoreError) as e:
                print(f"  send       stopped after {len(sent)}/{len(events)}: {type(e).__name__}")
                (RUNS / f"{rid}.sent.json").write_text(json.dumps(sent))
                return 1
            sent.append({"event_id": ev["event_id"], "message_id": r["MessageId"], "sequence": r.get("SequenceNumber")})
        (RUNS / f"{rid}.sent.json").write_text(json.dumps(sent, indent=1))
        print(f"  send       {rid}: {len(sent)} events, dedup rp-{rid}-<event_id>, correlation {rid}-<PNR>")
        group, outcomes, deadline = os.environ["LG"], {}, time.monotonic() + INSIGHTS_WAIT_S
        while time.monotonic() < deadline:
            time.sleep(POLL_S)
            outcomes = insights_outcomes(logs, group, rid, start, time.time() + 60)
            if all(e in outcomes for e in by_id):
                break
        print(f"  outcomes   {sum(1 for e in by_id if e in outcomes)}/{len(by_id)} events have a decider outcome")
        time.sleep(SETTLE_S)                                    # 60 s Firehose buffer + margin
        if queue_depth(sqs, os.environ["Q"]) or queue_depth(sqs, os.environ["DLQ"]):
            print("  settle     a queue is not empty after the wait")
        after = fingerprint(s3, ddb, by_id, sorted(set(days) | set(last_days())))
        (RUNS / f"{rid}.after.json").write_text(json.dumps(after, indent=1, sort_keys=True))
        differences = diff(before, after)
        v = verdict(list(by_id), outcomes, differences)
        for d in differences:
            print(f"  DIFF       {d}")
        for e, o in sorted(outcomes.items()):
            if o != {"refund.duplicate_skipped": 1}:
                print(f"  OUTCOME    {e}: {o}")
        print(f"  verdict    {v}  (idem {len(before['idem'])} items, tickets {len(before['tickets'])} items, "
              f"decisions {len(after['decisions'])} objects, firehose-errors {len(after['errors'])})")
        print(f"  next       re-run day10/capstone/sql/11_reconcile.sql: only replay_rows may change (+1 each)")
        return 0 if v == "UNCHANGED" else 4
    except Refused as e:
        print(f"REFUSED: {e}")
        return 3
    except (ClientError, BotoCoreError) as e:
        print(f"AWS error: {type(e).__name__} {getattr(e, 'response', {}).get('Error', {}).get('Code', '')}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
