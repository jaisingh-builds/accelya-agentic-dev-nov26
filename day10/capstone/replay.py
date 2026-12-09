#!/usr/bin/env python3
"""Day 10 capstone, Lab 3 (R5): replay a run from the S3 archive and prove the downstream state did not change.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/replay.py --run $L-d10-001
    python3 day10/capstone/replay.py --run $L-d10-001 --dry-run     # read the archive + fingerprint only, send nothing

1 before   fingerprint the downstream state: the run's items in the idempotency table ($IDEM), the run's tickets in
           the ticket-state table ($TICKETS), and every object under s3://$B/decisions/ (key, size, ETag)
2 read     s3://$B/archive/ (gzip JSON lines, step 5a): the ORIGINAL delivery of every event_id of the run
           (event_id = <run>-<PNR>; earlier replays are skipped, so a second replay sends the same events)
3 send     each body again, unchanged, to the FIFO queue $Q: MessageGroupId = PNR, a NEW MessageDeduplicationId,
           correlation_id <run>-<PNR>-<tag> (the tag is new per replay, so this replay can be filtered on its own)
4 outcomes wait until the decider has logged an outcome for EVERY replayed event (CloudWatch, $LG): expect
           refund.duplicate_skipped; anything else (reemitted, conflict, decided, retrying, dead_lettering) is listed
5 after    wait one Firehose buffer (60 s), fingerprint again, compare: UNCHANGED or CHANGED (with what changed)

Writes day10/runs/<run>-replay-<tag>.json. Exit 0 = every outcome duplicate_skipped and the state UNCHANGED.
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
RUNS = ROOT / "day10" / "runs"
OUTCOMES = {"refund.duplicate_skipped", "refund.reemitted", "refund.conflict", "refund.decided",
            "event.retrying", "event.dead_lettering", "event.rejected"}
FIREHOSE_BUFFER_S = 60


def say(step, msg):
    print(f"  [{step:<8}] {msg}", flush=True)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


# ---------- the archive ----------

def archived_events(s3, bucket, event_re):
    """{event_id: archive line} - the first delivery of each event of the run, replays excluded."""
    found = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="archive/"):
        for obj in sorted(page.get("Contents", []), key=lambda o: o["Key"]):
            raw = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
            try:
                raw = gzip.decompress(raw)
            except OSError:
                pass                                            # not gzipped: read as is
            for line in raw.decode("utf-8").splitlines():
                try:
                    rec = json.loads(line)
                    body = json.loads(rec["body"])
                except (ValueError, KeyError, TypeError):
                    continue                                    # a non-JSON body is not one of this run's events
                eid = body.get("event_id") if isinstance(body, dict) else None
                if not eid or not event_re.fullmatch(eid):
                    continue
                if "-rp" in (rec.get("correlation_id") or ""):
                    continue                                    # an earlier replay, not the original
                prev = found.get(eid)
                if prev is None or (rec.get("sent_timestamp") or "") < (prev.get("sent_timestamp") or ""):
                    found[eid] = rec
    return found


# ---------- the fingerprint ----------

def fingerprint(ddb, s3, env, run, tickets):
    idem, kw = [], {}
    while True:
        page = ddb.scan(TableName=env["IDEM"], FilterExpression="begins_with(event_id, :p)",
                        ExpressionAttributeValues={":p": {"S": f"{run}-"}}, ConsistentRead=True, **kw)
        idem += page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    idem.sort(key=lambda i: i["event_id"]["S"])
    tix = []
    for t in sorted(tickets):
        it = ddb.get_item(TableName=env["TICKETS"], Key={"ticket_number": {"S": t}}, ConsistentRead=True).get("Item")
        tix.append({"ticket_number": t, "item": it})
    objs = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=env["B"], Prefix="decisions/"):
        objs += [(o["Key"], o["Size"], o["ETag"]) for o in page.get("Contents", [])]
    objs.sort()
    return {"idempotency": {"items": len(idem), "sha": sha(idem)},
            "tickets": {"items": sum(1 for t in tix if t["item"]), "sha": sha(tix),
                        "states": {t["ticket_number"]: (t["item"] or {}).get("state", {}).get("S") for t in tix},
                        "versions": {t["ticket_number"]: (t["item"] or {}).get("version", {}).get("N") for t in tix}},
            "decisions_s3": {"objects": len(objs), "bytes": sum(o[1] for o in objs), "sha": sha(objs)}}


def show(label, fp):
    say(label, f"idempotency {fp['idempotency']['items']} items sha {fp['idempotency']['sha']}  |  "
               f"tickets {fp['tickets']['items']} sha {fp['tickets']['sha']}  |  "
               f"decisions/ {fp['decisions_s3']['objects']} objects {fp['decisions_s3']['bytes']} B "
               f"sha {fp['decisions_s3']['sha']}")


# ---------- the outcomes ----------

def outcomes(logs, group, tag, start_ms):
    """{correlation_id: [messages]} for every decider line of THIS replay (the tag is one token in correlation_id)."""
    out, kw = {}, {}
    while True:
        page = logs.filter_log_events(logGroupName=group, startTime=start_ms, filterPattern=f'"{tag}"', **kw)
        for e in page.get("events", []):
            try:
                line = json.loads(e["message"][e["message"].index("{"):])
            except ValueError:
                continue
            cid = line.get("correlation_id", "")
            if tag in cid and line.get("message") in OUTCOMES:
                out.setdefault(cid, []).append(line["message"])
        if not page.get("nextToken"):
            return out
        kw["nextToken"] = page["nextToken"]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    ap.add_argument("--timeout", type=int, default=420, help="seconds to wait for every outcome (default 420)")
    ap.add_argument("--dry-run", action="store_true", help="read the archive and fingerprint; send nothing")
    a = ap.parse_args()
    run = a.run
    if not re.fullmatch(r"[A-Za-z0-9-]{1,33}", run):
        print("run id: letters, digits and hyphens, at most 33 characters"); return 2
    env = {k: os.environ.get(k) for k in ("B", "Q", "IDEM", "TICKETS", "LG")}
    missing = [k for k, v in env.items() if not v]
    if missing:
        print("not set: " + " ".join(missing) + "  ->  source day10/scripts/env.sh <your-id>"); return 2
    tag = "rp" + datetime.now(timezone.utc).strftime("%m%d%H%M%S")     # letters+digits only: one log-filter token
    event_re = re.compile(re.escape(run) + r"-[A-Z0-9]{6}")
    s3, ddb, sqs, logs = boto3.client("s3"), boto3.client("dynamodb"), boto3.client("sqs"), boto3.client("logs")

    # 2 first: the archive tells us which tickets the run touched (for the ticket fingerprint)
    events = archived_events(s3, env["B"], event_re)
    if not events:
        say("read", f"no archived event of run {run} under s3://{env['B']}/archive/ (Firehose buffers 60 s)")
        return 1
    bodies = {eid: json.loads(rec["body"]) for eid, rec in events.items()}
    tickets = {b["ticket_number"] for b in bodies.values() if "ticket_number" in b}
    say("read", f"{len(events)} events of run {run} in the archive (original deliveries): "
                + ", ".join(sorted(events)))

    before = fingerprint(ddb, s3, env, run, tickets)
    show("before", before)
    report = {"run": run, "tag": tag, "events": sorted(events), "before": before}
    if a.dry_run:
        say("dry-run", "nothing sent")
        return 0

    # 3 send the archived bodies again, byte for byte
    start_ms = int(time.time() * 1000) - 5000
    sent = {}
    for eid in sorted(events):
        body, pnr = events[eid]["body"], bodies[eid]["pnr"]
        cid = f"{run}-{pnr}-{tag}"
        sqs.send_message(QueueUrl=env["Q"], MessageBody=body, MessageGroupId=pnr,
                         MessageDeduplicationId=f"{eid}-{tag}",
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent[cid] = eid
    say("send", f"{len(sent)} events sent to {env['Q'].rsplit('/', 1)[-1]}  correlation_id <run>-<PNR>-{tag}")

    # 4 wait for an outcome for EVERY replayed event
    t0, got = time.time(), {}
    while time.time() - t0 < a.timeout:
        got = outcomes(logs, env["LG"], tag, start_ms)
        if all(cid in got for cid in sent):
            break
        say("outcomes", f"{len(got)}/{len(sent)} have an outcome so far; waiting")
        time.sleep(15)
    final = {cid: got.get(cid, ["NO OUTCOME YET"])[-1] for cid in sent}
    for cid in sorted(final):
        say("outcomes", f"{sent[cid]:<22} {final[cid]}")
    all_skipped = all(m == "refund.duplicate_skipped" for m in final.values())

    # 5 after: one Firehose buffer, so anything the replay emitted would have landed in decisions/
    say("after", f"waiting {FIREHOSE_BUFFER_S + 15} s (Firehose buffer) before the second fingerprint")
    time.sleep(FIREHOSE_BUFFER_S + 15)
    after = fingerprint(ddb, s3, env, run, tickets)
    show("after", after)
    changed = [k for k in before if before[k] != after[k]]
    verdict = "UNCHANGED" if not changed else "CHANGED: " + ", ".join(changed)
    report.update(outcomes={sent[c]: m for c, m in final.items()}, after=after, verdict=verdict)
    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{run}-replay-{tag}.json"
    out.write_text(json.dumps(report, indent=1, default=str) + "\n")
    n_skip = sum(m == "refund.duplicate_skipped" for m in final.values())
    print(f"replay {tag}: {len(sent)} sent, {n_skip}/{len(sent)} refund.duplicate_skipped, state {verdict}"
          f"  ->  {out.relative_to(ROOT).as_posix()}")
    print(f"trace it: python3 day9/scripts/insights.py trace 30 --run {tag}")
    return 0 if all_skipped and not changed else 1


if __name__ == "__main__":
    sys.exit(main())
