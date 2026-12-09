#!/usr/bin/env python3
"""Lab 3 (R5): replay one run from the archive and prove the downstream state did not change.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/replay.py --run $L-d10-001                 # tag defaults to rp<HHMMSS>
    python3 day10/capstone/replay.py --run $L-d10-001 --tag rp1 --dry-run   # read + fingerprint, send nothing

1 read      s3://$B/archive/ (gzip JSON lines). The run's ORIGINAL deliveries are the lines whose correlation_id is
            exactly <run>-<PNR> (a replay's own lines are <run>-<tag>-<PNR>, so a replay never replays a replay).
            One event per event_id (SQS/Firehose may have delivered it twice); the body is kept byte-for-byte, so
            the decider computes the same payload hash -> duplicate, not R-CONFLICT.
2 before    fingerprint, scoped to the run's event_ids and tickets (other traffic in the estate can't move it):
              idempotency  $IDEM items (ConsistentRead)          sha256 + count, and every item emitted=true
              tickets      $TICKETS items (ConsistentRead)       sha256 + count
              decisions    every decisions/ line for those ids   sha256 + raw line count (a re-emit adds a line)
            Refuses to start if a decision is not in decisions/ yet (the 60 s Firehose buffer): a before taken
            too early would make an honest replay look like a change.
3 send      to the FIFO queue $Q in original order: MessageGroupId = PNR (per-PNR order kept), a NEW
            MessageDeduplicationId <event_id>-<tag> (the API used event_id: SQS would silently drop the replay
            inside its 5-minute window and you'd "prove" nothing), correlation_id <run>-<tag>-<PNR>.
4 outcomes  wait until the decider logged a terminal line for EVERY replayed correlation_id (event.retrying is not
            terminal), then wait out the Firehose buffer so a wrongful re-emit would have landed.
5 after     the same fingerprint; verdict UNCHANGED only if all N outcomes are refund.duplicate_skipped AND the
            three fingerprints are equal. Evidence: day10/capstone/runs/<run>-<tag>.replay.json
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

RUNS = Path(__file__).resolve().parent / "runs"
TERMINAL = {"refund.decided", "refund.duplicate_skipped", "refund.reemitted", "refund.conflict",
            "event.rejected", "event.dead_lettering"}
FIREHOSE_BUFFER_S = 90                                # 60 s buffer + margin


def decider_log_group():
    """The decider's log group, from L (the template's name). Not $LG: Git Bash rewrites a value starting with '/'
    into a Windows path (C:/Program Files/Git/aws/...) when it starts a Windows python."""
    if os.environ.get("L"):
        return f"/aws/lambda/accelya-m8-{os.environ['L']}-refund-decider"
    lg = os.environ.get("LG", "")
    return lg[lg.find("/aws/"):] if "/aws/" in lg else lg


def say(step, msg):
    print(f"[{step}] {msg}", flush=True)


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def s3_lines(s3, bucket, prefix):
    """Every JSON line under prefix (Firehose objects are GZIP)."""
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            raw = s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read()
            if raw[:2] == b"\x1f\x8b":
                raw = gzip.decompress(raw)
            for line in raw.decode("utf-8").splitlines():
                if line.strip():
                    try:
                        yield json.loads(line)
                    except ValueError:
                        continue


# ---------------------------------------------------------------- 1 read
def read_archive(s3, bucket, run):
    original = re.compile(rf"^{re.escape(run)}-[A-Z0-9]{{6}}$")
    events = {}
    for line in s3_lines(s3, bucket, "archive/"):
        if not original.match(line.get("correlation_id") or ""):
            continue
        try:
            ev = json.loads(line["body"])
            eid = ev["event_id"]
        except (ValueError, KeyError, TypeError):
            say("read", f"WARNING: an archived body for {line.get('correlation_id')} is not a valid event: skipped")
            continue
        first = events.get(eid)
        if first and first["body"] != line["body"]:
            say("read", f"WARNING: {eid} archived with two different bodies: replaying the first (R-CONFLICT risk)")
        if not first or int(line.get("sent_timestamp") or 0) < int(first["sent_timestamp"] or 0):
            events[eid] = {"event_id": eid, "pnr": ev["pnr"], "ticket_number": ev["ticket_number"],
                           "body": line["body"], "sent_timestamp": line.get("sent_timestamp"),
                           "correlation_id": line["correlation_id"]}
    return sorted(events.values(), key=lambda e: (int(e["sent_timestamp"] or 0), e["event_id"]))


# ---------------------------------------------------------------- 2 / 5 fingerprint
def get_items(ddb, table, key, values):
    out = []
    for v in sorted(set(values)):
        item = ddb.get_item(TableName=table, Key={key: {"S": v}}, ConsistentRead=True).get("Item")
        if item:
            out.append(item)
    return out


def fingerprint(s3, ddb, events):
    ids = [e["event_id"] for e in events]
    idem = get_items(ddb, os.environ["IDEM"], "event_id", ids)
    tickets = get_items(ddb, os.environ["TICKETS"], "ticket_number", [e["ticket_number"] for e in events])
    want = set(ids)
    lines = sorted((json.dumps(r, sort_keys=True) for r in s3_lines(s3, os.environ["B"], "decisions/")
                    if r.get("event_id") in want), key=str)
    decided = {json.loads(l)["event_id"] for l in lines}
    return {
        "idempotency": {"count": len(idem), "sha256": sha(idem),
                        "not_emitted": sorted(i["event_id"]["S"] for i in idem if not i.get("emitted", {}).get("BOOL"))},
        "tickets": {"count": len(tickets), "sha256": sha(tickets),
                    "states": dict(sorted((t["ticket_number"]["S"], t["state"]["S"]) for t in tickets))},
        "decisions": {"lines": len(lines), "distinct_event_ids": len(decided), "sha256": sha(lines),
                      "missing": sorted(want - decided)},
    }


def show(label, fp):
    say(label, f"idempotency {fp['idempotency']['count']} {fp['idempotency']['sha256'][:12]}  "
               f"tickets {fp['tickets']['count']} {fp['tickets']['sha256'][:12]}  "
               f"decisions {fp['decisions']['lines']} lines/{fp['decisions']['distinct_event_ids']} ids "
               f"{fp['decisions']['sha256'][:12]}")


# ---------------------------------------------------------------- 3 send
def send(sqs, events, run, tag):
    sent = []
    for e in events:
        cid = f"{run}-{tag}-{e['pnr']}"
        r = sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=e["body"], MessageGroupId=e["pnr"],
                             MessageDeduplicationId=f"{e['event_id']}-{tag}",
                             MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"event_id": e["event_id"], "pnr": e["pnr"], "correlation_id": cid, "message_id": r["MessageId"]})
    return sent


# ---------------------------------------------------------------- 4 outcomes
def outcomes(cids, prefix, since_ms, timeout_s):
    logs, deadline = boto3.client("logs"), time.time() + timeout_s
    while True:
        seen = {}
        kw = {"logGroupName": decider_log_group(), "startTime": since_ms,
              "filterPattern": f'{{ $.correlation_id = "{prefix}*" }}'}
        for page in logs.get_paginator("filter_log_events").paginate(**kw):
            for ev in page.get("events", []):
                try:
                    line = json.loads(ev["message"])
                except ValueError:
                    continue
                if line.get("correlation_id") in cids and line.get("message") in TERMINAL:
                    seen.setdefault(line["correlation_id"], []).append(line["message"])
        if set(seen) >= cids or time.time() > deadline:
            return seen
        say("wait", f"{len(seen)}/{len(cids)} replayed events have an outcome")
        time.sleep(15)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True)
    ap.add_argument("--tag", default="rp" + datetime.now(timezone.utc).strftime("%H%M%S"),
                    help="replay tag: new dedup ids and the correlation filter (letters/digits)")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--dry-run", action="store_true", help="read and fingerprint only")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9-]+", a.run) or not re.fullmatch(r"[A-Za-z0-9]{1,12}", a.tag):
        sys.exit("run: letters, digits, hyphens; tag: 1-12 letters/digits")
    missing = [n for n in ("B", "Q", "LG", "IDEM", "TICKETS") if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id>")
    s3, ddb, sqs = boto3.client("s3"), boto3.client("dynamodb"), boto3.client("sqs")

    events = read_archive(s3, os.environ["B"], a.run)
    if not events:
        sys.exit(f"no archived events with correlation_id {a.run}-<PNR> in s3://{os.environ['B']}/archive/ "
                 "(Firehose buffers 60 s: try again in a minute)")
    say("read", f"{len(events)} distinct events of run {a.run} in the archive")

    before = fingerprint(s3, ddb, events)
    show("before", before)
    if before["decisions"]["missing"] or before["idempotency"]["not_emitted"] or \
            before["idempotency"]["count"] != len(events):
        sys.exit("the run is not settled yet (decision not in decisions/, or not emitted): wait for Firehose and "
                 f"check bash day9/scripts/queues.sh. missing={before['decisions']['missing']} "
                 f"not_emitted={before['idempotency']['not_emitted']}")
    if a.dry_run:
        return 0

    since = int(time.time() * 1000) - 5_000
    sent = send(sqs, events, a.run, a.tag)
    say("send", f"{len(sent)} events to {os.environ['Q'].rsplit('/', 1)[-1]}, tag {a.tag}, "
                f"correlation {a.run}-{a.tag}-<PNR>")
    cids = {s["correlation_id"] for s in sent}
    got = outcomes(cids, f"{a.run}-{a.tag}-", since, a.timeout)
    say("wait", f"all outcomes in: {len(got)}/{len(cids)}; waiting {FIREHOSE_BUFFER_S} s so a wrongful re-emit "
                "would have reached decisions/")
    time.sleep(FIREHOSE_BUFFER_S)

    after = fingerprint(s3, ddb, events)
    show("after", after)
    per = {c: got.get(c, ["NO OUTCOME"]) for c in sorted(cids)}
    counts = {}
    for msgs in per.values():
        for m in msgs:
            counts[m] = counts.get(m, 0) + 1
    same = {k: before[k]["sha256"] == after[k]["sha256"] for k in ("idempotency", "tickets", "decisions")}
    all_skipped = all(msgs == ["refund.duplicate_skipped"] for msgs in per.values())
    verdict = "UNCHANGED" if all(same.values()) and all_skipped else "CHANGED"

    print(f"\n  outcomes of replay {a.tag}: " + ", ".join(f"{k} x{v}" for k, v in sorted(counts.items())))
    for k, v in same.items():
        print(f"  {k:<12} before {before[k]['sha256'][:16]}  after {after[k]['sha256'][:16]}  "
              f"{'same' if v else 'DIFFERENT'}")
    print(f"\nreplay {a.run}/{a.tag}: {len(sent)} sent, {len(got)} with an outcome -> {verdict}")
    RUNS.mkdir(parents=True, exist_ok=True)
    out = RUNS / f"{a.run}-{a.tag}.replay.json"
    out.write_text(json.dumps({"run": a.run, "tag": a.tag, "sent": sent, "outcomes": per, "before": before,
                               "after": after, "same": same, "verdict": verdict}, indent=1) + "\n")
    print(f"evidence -> {out}\ntrace:   python3 day9/scripts/insights.py trace 30 --run {a.run}-{a.tag}")
    return 0 if verdict == "UNCHANGED" else 1


if __name__ == "__main__":
    sys.exit(main())
