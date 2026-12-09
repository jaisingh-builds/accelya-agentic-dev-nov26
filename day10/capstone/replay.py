#!/usr/bin/env python3
"""Capstone R5: replay a run from the S3 archive and prove the downstream state did not change.

    python3 day10/capstone/replay.py --run $L-d10-001            # after capstone_flow.py, once the run is decided

1  read the run's events from s3://$B/archive/ (Firehose output: gzipped JSON lines, one line per SQS message)
2  wait until the state is settled, then fingerprint it: idempotency table, ticket-state table, decisions/ in S3
3  send every event again to the FIFO queue $Q: body byte-for-byte as archived (a changed body is R-CONFLICT, not a
   duplicate), MessageGroupId = PNR, a NEW MessageDeduplicationId, correlation_id <run>-<PNR>-replay
4  wait until EVERY replayed event has an outcome in the decider log, then wait out Firehose's 60 s buffer
5  fingerprint again. Verdict UNCHANGED only if all three match AND every outcome is refund.duplicate_skipped.

Boundary answers for the hops this script adds: replay -> sqs(refund_events): push, async (the decider consumes), payload =
the archived event, role = user with sqs:SendMessage on $Q, failure = stop and say so (nothing is half-sent silently),
correlation id = <run>-<PNR>-replay in a message attribute, the same place the API puts it.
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
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

from capstone_common import FlowError, log, need

HERE = Path(__file__).resolve().parent
RUNS = HERE / "runs"
RUN_OK = re.compile(r"[A-Za-z0-9-]{1,40}")
OUTCOMES = {"refund.duplicate_skipped", "refund.decided", "refund.reemitted", "refund.conflict",
            "event.retrying", "event.dead_lettering", "event.rejected"}
SETTLE_SECONDS = 75                   # Firehose buffers 60 s: a decision wrongly emitted by the replay would land by then


def parse_lines(data):
    """One archive object -> its JSON records. Firehose gzips; plain JSON lines are accepted too."""
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return [json.loads(line) for line in data.decode("utf-8").splitlines() if line.strip()]


def read_jsonl(s3, bucket, prefix):
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        for obj in page.get("Contents", []):
            yield from parse_lines(s3.get_object(Bucket=bucket, Key=obj["Key"])["Body"].read())


def originals(lines, run):
    """{event_id: (pnr, body)} for the run's ORIGINAL archive lines: not the -replay ones, first copy of each event."""
    out = {}
    for line in lines:
        cid = line.get("correlation_id", "")
        if not cid.startswith(f"{run}-") or cid.endswith("-replay"):
            continue
        try:
            ev = json.loads(line["body"])
        except (KeyError, ValueError):
            continue
        if isinstance(ev, dict) and "event_id" in ev and "pnr" in ev:
            out.setdefault(ev["event_id"], (ev["pnr"], line["body"]))
    return out


def scan(ddb, table):
    kw = {}
    while True:
        page = ddb.scan(TableName=table, ConsistentRead=True, **kw)
        yield from page.get("Items", [])
        if "LastEvaluatedKey" not in page:
            return
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def digest(rows):
    rows = sorted(rows)
    return {"count": len(rows), "sha256": hashlib.sha256(json.dumps(rows).encode()).hexdigest()[:16]}


def fingerprint(ddb, s3, env):
    """(fingerprint, emitted idempotency event_ids, decided event_ids in S3): the state a replay must not change."""
    idem = [(i["event_id"]["S"], i["payload_sha256"]["S"], hashlib.sha256(i["record"]["S"].encode()).hexdigest(),
             i.get("emitted", {}).get("BOOL", False)) for i in scan(ddb, env["IDEM"])]
    tickets = [(i["ticket_number"]["S"], i["state"]["S"], int(i["version"]["N"]), i.get("last_event_id", {}).get("S", ""))
               for i in scan(ddb, env["TICKETS"])]
    decisions = [(d.get("decision_id"), d.get("decision"), d.get("refund_rule_id"), d.get("refund_amount"))
                 for d in read_jsonl(s3, env["B"], "decisions/")]
    fp = {"idempotency": digest(idem), "tickets": digest(tickets), "decisions": digest(decisions)}
    return fp, {r[0] for r in idem if r[3]}, {r[0] for r in decisions}


def poll(fetch, done, what, timeout, interval=15):
    deadline = time.monotonic() + timeout
    while True:
        value = fetch()
        if done(value):
            return value
        if time.monotonic() >= deadline:
            raise FlowError("internal", f"{what}_timeout")
        time.sleep(interval)


def replay_outcomes(logs, group, run, since_ms):
    """{event_id: last outcome message} from the decider log, for this run's -replay correlation ids only."""
    seen, kw = {}, {"logGroupName": group, "startTime": since_ms, "filterPattern": f'"{run}"'}
    while True:
        page = logs.filter_log_events(**kw)
        for e in page["events"]:
            try:
                rec = json.loads(e["message"])
            except ValueError:
                continue
            if rec.get("correlation_id", "").endswith("-replay") and rec.get("message") in OUTCOMES and rec.get("event_id"):
                seen[rec["event_id"]] = rec["message"]
        if "nextToken" not in page:
            return seen
        kw["nextToken"] = page["nextToken"]


def replay(run, settle, env):
    need("B", "Q", "IDEM", "TICKETS", "L")
    run_file = RUNS / f"{run}.json"
    if not run_file.exists():
        print(f"missing {run_file}: run capstone_flow.py --run {run} first (it records the event ids)", file=sys.stderr)
        raise FlowError("internal", "run_file_missing")
    expected = {e["event_id"] for e in json.loads(run_file.read_text())["events"]}
    s3, ddb, sqs, logs = boto3.client("s3"), boto3.client("dynamodb"), boto3.client("sqs"), boto3.client("logs")
    group = f"/aws/lambda/accelya-m8-{env['L']}-refund-decider"

    archived = poll(lambda: originals(read_jsonl(s3, env["B"], "archive/"), run), lambda d: expected <= d.keys(), "archive", 300)
    log("INFO", "archive.read", run, boundary="replay->s3(archive)", bucket=env["B"], record_count=len(expected))

    before, _, _ = poll(lambda: fingerprint(ddb, s3, env),
                        lambda r: expected <= r[1] and expected <= r[2], "settle", 300)
    log("INFO", "state.fingerprinted", run, record_count=before["idempotency"]["count"])

    since = int(datetime.now(timezone.utc).timestamp() * 1000) - 5000
    for event_id in sorted(expected):
        pnr, body = archived[event_id]
        sqs.send_message(QueueUrl=env["Q"], MessageBody=body, MessageGroupId=pnr, MessageDeduplicationId=uuid.uuid4().hex,
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": f"{run}-{pnr}-replay"}})
        log("INFO", "replay.sent", f"{run}-{pnr}-replay", boundary="replay->sqs(refund_events)", event_id=event_id)

    outcomes = poll(lambda: replay_outcomes(logs, group, run, since), lambda o: expected <= o.keys(), "outcomes", 300)
    log("INFO", "outcomes.counted", run, boundary="replay->logs(decider)", record_count=len(outcomes))
    time.sleep(settle)
    after, _, _ = fingerprint(ddb, s3, env)

    counts = {m: sum(1 for v in outcomes.values() if v == m) for m in sorted(set(outcomes.values()))}
    same = {k: before[k] == after[k] for k in before}
    unchanged = all(same.values()) and counts == {"refund.duplicate_skipped": len(expected)}
    result = {"run": run, "events_replayed": len(expected), "outcomes": counts, "before": before, "after": after,
              "verdict": "UNCHANGED" if unchanged else "CHANGED"}
    (RUNS / f"{run}.replay.json").write_text(json.dumps(result, indent=1) + "\n")
    print(f"\nreplay of {run}: {len(expected)} events sent")
    print("outcomes in the decider log: " + ", ".join(f"{m}={n}" for m, n in counts.items()))
    for k in before:
        print(f"  {k:<12} before {before[k]['count']:>4} rows {before[k]['sha256']}   after {after[k]['count']:>4} rows {after[k]['sha256']}   "
              + ("same" if same[k] else "DIFFERENT"))
    print(f"VERDICT: {result['verdict']}   (details: day10/capstone/runs/{run}.replay.json)")
    return unchanged


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, help="the run to replay, e.g. <id>-d10-001")
    ap.add_argument("--settle", type=int, default=SETTLE_SECONDS, help="seconds to wait before the 'after' fingerprint")
    a = ap.parse_args()
    if not RUN_OK.fullmatch(a.run):
        print("run id: letters, digits and hyphens only, at most 40 characters", file=sys.stderr)
        return 2
    try:
        return 0 if replay(a.run, a.settle, os.environ) else 1
    except FlowError as e:
        log("ERROR", "replay.failed", a.run, boundary=e.boundary, error_type="FlowError", error_code=e.code)
    except ClientError as e:
        log("ERROR", "replay.failed", a.run, boundary="replay->aws", error_type="ClientError", error_code=e.response["Error"]["Code"])
    except (ValueError, KeyError):
        log("ERROR", "replay.failed", a.run, boundary="replay->s3(archive)", error_type="BadRecord", error_code="archive_line")
    return 1


if __name__ == "__main__":
    sys.exit(main())
