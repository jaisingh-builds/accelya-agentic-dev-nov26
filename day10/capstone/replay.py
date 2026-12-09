#!/usr/bin/env python3
"""Day 10 Lab 3 (R5): replay a run from the archive and prove the downstream state didn't change.

    python3 day10/capstone/replay.py --run <id>-d10-001            # needs: source day10/scripts/env.sh <id>

  1 fingerprint BEFORE   idempotency table ($IDEM), ticket table ($TICKETS), decisions/ in $B: item counts and a
                         sha256 over every item / object (key, etag, size), sorted, so any write shows up
  2 read the archive     s3://$B/archive/: the run's events (correlation_id <run>-<PNR>), one per event_id, earlier
                         replays excluded; the body is sent EXACTLY as it was archived
  3 replay               to $Q: MessageGroupId = the PNR (archived message_group_id), a NEW MessageDeduplicationId
                         (replay-<tag>-<event_id>, so the FIFO 5-minute dedup can't hide the replay), and
                         correlation_id = <run>-rpl-<tag>-<PNR>: one prefix finds this replay and nothing else
  4 wait                 until EVERY replayed event has a terminal outcome in the decider's log (duplicate_skipped,
                         decided, reemitted, conflict, rejected, dead_lettering), then 70 s more so Firehose would have
                         delivered any decision it was wrongly given
  5 fingerprint AFTER    the same three, compared with BEFORE
Verdict UNCHANGED only if every replayed event is refund.duplicate_skipped AND all three fingerprints are identical.
Exit 0 = UNCHANGED, 1 = changed / timed out / failed. Identifiers and counts only on screen; the report goes to
day10/runs/<run>-replay-<tag>.json.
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

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
TERMINAL = {"refund.duplicate_skipped", "refund.decided", "refund.reemitted", "refund.conflict", "event.rejected",
            "event.dead_lettering"}
OUTCOME_WAIT_S, FIREHOSE_FLUSH_S = 600, 70


class ReplayError(Exception):
    """A step failed: the message says which one and why."""


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise ReplayError(f"not set: {', '.join(missing)}. Run: source day10/scripts/env.sh <your-id>")
    return [os.environ[n] for n in names]


# ---------------------------------------------------------------- fingerprints
def _sha(lines):
    h = hashlib.sha256()
    for line in sorted(lines):
        h.update(line.encode() + b"\n")
    return h.hexdigest()


def table_fingerprint(ddb, table):
    """Every item, canonical JSON, sorted: one changed attribute (emitted, version, record) changes the hash."""
    items, kw = [], {}
    while True:
        page = ddb.scan(TableName=table, ConsistentRead=True, **kw)
        items += [json.dumps(i, sort_keys=True, separators=(",", ":")) for i in page.get("Items", [])]
        if "LastEvaluatedKey" not in page:
            return {"count": len(items), "sha256": _sha(items)}
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def prefix_fingerprint(s3, bucket, prefix):
    """Every object under the prefix: key, size and the sha256 of its CONTENT (downloaded), not just the ETag, so a
    new decision file, a rewritten one or one with the same size but different bytes all change the fingerprint."""
    objs = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for o in page.get("Contents", []):
            body = s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read()
            objs.append(f"{o['Key']}|{o['Size']}|{hashlib.sha256(body).hexdigest()}")
    return {"count": len(objs), "sha256": _sha(objs)}


def fingerprint(ddb, s3, idem, tickets, bucket):
    return {"idempotency": table_fingerprint(ddb, idem), "tickets": table_fingerprint(ddb, tickets),
            "decisions": prefix_fingerprint(s3, bucket, "decisions/")}


def show(label, fp):
    return f"{label}: " + "  ".join(f"{k} {v['count']} ({v['sha256'][:12]})" for k, v in fp.items())


# ---------------------------------------------------------------- the archive
def archived_events(s3, bucket, run):
    """The run's archived SQS records, one per event_id (the first archived copy), replays excluded."""
    prefix, out = f"{run}-", {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix="archive/"):
        for o in sorted(page.get("Contents", []), key=lambda x: x["Key"]):
            raw = s3.get_object(Bucket=bucket, Key=o["Key"])["Body"].read()
            text = gzip.decompress(raw).decode("utf-8") if raw[:2] == b"\x1f\x8b" else raw.decode("utf-8")
            for line in text.splitlines():
                if not line.strip():
                    continue
                rec = json.loads(line)
                cid = rec.get("correlation_id") or ""
                if not cid.startswith(prefix) or cid.startswith(f"{run}-rpl-"):
                    continue
                try:
                    eid = json.loads(rec["body"]).get("event_id")
                except (ValueError, AttributeError):
                    eid = None
                if eid and eid not in out:
                    out[eid] = rec
    return out


# ---------------------------------------------------------------- outcomes in the decider's log
def outcomes(logs, group, cid_prefix, since_ms):
    """event_id -> list of (ts, message) for this replay's lines."""
    seen = {}
    for page in logs.get_paginator("filter_log_events").paginate(logGroupName=group, startTime=since_ms,
                                                                 filterPattern=f'"{cid_prefix}"'):
        for e in page["events"]:
            msg = e["message"]
            try:
                d = json.loads(msg[msg.index("{"):])
            except ValueError:
                continue
            if not str(d.get("correlation_id", "")).startswith(cid_prefix):
                continue
            key = d.get("event_id") or d.get("correlation_id")
            seen.setdefault(key, []).append((d.get("ts", ""), d.get("message", "")))
    return seen


def main():
    ap = argparse.ArgumentParser(description="Day 10 capstone: replay a run from the archive, prove nothing changed")
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    a = ap.parse_args()
    import boto3
    try:
        b, q, idem, tickets, learner = need("B", "Q", "IDEM", "TICKETS", "L")
        group = f"/aws/lambda/accelya-m8-{learner}-refund-decider"
        ddb, s3, sqs, logs = boto3.client("dynamodb"), boto3.client("s3"), boto3.client("sqs"), boto3.client("logs")
        tag = datetime.now(timezone.utc).strftime("%H%M%S")
        cid_prefix = f"{a.run}-rpl-{tag}-"

        before = fingerprint(ddb, s3, idem, tickets, b)
        print("  " + show("before", before))

        events = archived_events(s3, b, a.run)
        if not events:
            raise ReplayError(f"no archived events for run {a.run} under s3://{b}/archive/")
        print(f"  archive: {len(events)} event(s) of run {a.run}")

        since = int(time.time() * 1000) - 5000
        sent = {}
        for eid, rec in sorted(events.items()):
            pnr = rec.get("message_group_id") or json.loads(rec["body"]).get("pnr")
            cid = f"{cid_prefix}{pnr}"
            sqs.send_message(QueueUrl=q, MessageBody=rec["body"], MessageGroupId=pnr,
                             MessageDeduplicationId=f"replay-{tag}-{eid}",
                             MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
            sent[eid] = cid
        print(f"  replay:  {len(sent)} event(s) sent to {q.rsplit('/', 1)[-1]}  (correlation_id {cid_prefix}<PNR>)")

        deadline, got = time.time() + OUTCOME_WAIT_S, {}
        while time.time() < deadline:
            time.sleep(15)
            got = outcomes(logs, group, cid_prefix, since)
            done = [e for e in sent if any(m in TERMINAL for _, m in got.get(e, []))]
            print(f"  waiting: {len(done)}/{len(sent)} replayed event(s) have an outcome")
            if len(done) == len(sent):
                break
        else:
            raise ReplayError(f"timed out after {OUTCOME_WAIT_S} s: not every replayed event has an outcome yet")
        print(f"  outcomes complete; waiting {FIREHOSE_FLUSH_S} s for any Firehose delivery before the after-fingerprint")
        time.sleep(FIREHOSE_FLUSH_S)
        after = fingerprint(ddb, s3, idem, tickets, b)
        print("  " + show("after ", after))

        final = {e: [m for _, m in sorted(got.get(e, [])) if m in TERMINAL] for e in sent}
        skipped = [e for e, ms in final.items() if ms == ["refund.duplicate_skipped"]]
        for e, ms in sorted(final.items()):
            print(f"    {e:<22} {sent[e]:<36} {', '.join(ms)}")
        same = {k: before[k] == after[k] for k in before}
        verdict = "UNCHANGED" if len(skipped) == len(sent) and all(same.values()) else "CHANGED"
        RUNS.mkdir(parents=True, exist_ok=True)
        report = {"run": a.run, "replay_tag": tag, "correlation_prefix": cid_prefix, "sent": len(sent),
                  "outcomes": final, "before": before, "after": after, "identical": same, "verdict": verdict}
        (RUNS / f"{a.run}-replay-{tag}.json").write_text(json.dumps(report, indent=1) + "\n")
        print(f"replay {a.run} ({tag}): {len(skipped)}/{len(sent)} refund.duplicate_skipped; "
              + ", ".join(f"{k} {'same' if v else 'CHANGED'}" for k, v in same.items())
              + f"  ->  {verdict}  (day10/runs/{a.run}-replay-{tag}.json)")
        print(f"trace:   python3 day9/scripts/insights.py trace 30 --run {cid_prefix.rstrip('-')}")
        return 0 if verdict == "UNCHANGED" else 1
    except ReplayError as e:
        print(f"FAILED  {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
