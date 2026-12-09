import argparse
import json
import os
import sys
import time
import uuid

from botocore.exceptions import BotoCoreError, ClientError

from common import RUNS, client, fingerprint, json_records, log, need, save, table_rows, validate_run, wait_for


def select_events(envelopes, plan):
    expected = {e["event_id"]: e for e in plan["events"]}
    selected = {}
    for envelope in envelopes:
        if not envelope.get("correlation_id", "").startswith(plan["run"] + "-"):
            continue
        raw = envelope["body"]
        event = json.loads(raw)
        eid = event.get("event_id")
        if eid not in expected or event != expected[eid]:
            raise RuntimeError("archive_event_not_in_plan_or_changed")
        if eid in selected and json.loads(selected[eid]) != event:
            raise RuntimeError("archive_conflicting_event")
        selected[eid] = raw
    if set(selected) != set(expected):
        raise RuntimeError("archive_event_set_incomplete")
    return selected


def snapshot(ddb, s3, expected):
    idem = table_rows(ddb, os.environ["IDEM"])
    ticket_rows = table_rows(ddb, os.environ["TICKETS"])
    decisions = list(json_records(s3, os.environ["B"], "decisions/"))
    committed = {r["event_id"]["S"] for r in idem if r.get("emitted", {}).get("BOOL") is True}
    archived = {r.get("event_id") for r in decisions}
    if not expected <= committed or not expected <= archived:
        return None
    return {"idempotency": fingerprint(idem), "tickets": fingerprint(ticket_rows),
            "decisions": fingerprint(decisions)}


def replay_outcomes(logs, group, prefix, started, expected):
    found = set()
    for page in logs.get_paginator("filter_log_events").paginate(
            logGroupName=group, startTime=started, filterPattern='{ $.message = "refund.duplicate_skipped" }'):
        for record in page.get("events", []):
            line = json.loads(record["message"])
            if line.get("correlation_id", "").startswith(prefix + "-"):
                found.add(line.get("event_id"))
    if found - expected:
        raise RuntimeError("unexpected_replay_outcome")
    return sorted(found) if found == expected else None


def execute(run, settle_seconds):
    need("B", "Q", "IDEM", "TICKETS", "FN", "L")
    plan = json.loads((RUNS / f"{run}.json").read_text(encoding="utf-8"))
    if plan.get("run") != run or len(plan.get("events", [])) != 6:
        raise RuntimeError("invalid_run_plan")
    expected = {e["event_id"] for e in plan["events"]}
    if len(expected) != 6 or set(plan.get("sent_event_ids", [])) != expected:
        raise RuntimeError("original_run_not_fully_sent")
    s3, ddb, sqs, logs = client("s3"), client("dynamodb"), client("sqs"), client("logs")
    wait_for(lambda: snapshot(ddb, s3, expected), 600, interval=15)
    time.sleep(settle_seconds)
    before = snapshot(ddb, s3, expected)
    if before is None:
        raise RuntimeError("baseline_not_ready")
    selected = select_events(json_records(s3, os.environ["B"], "archive/"), plan)
    token = uuid.uuid4().hex[:8]
    prefix = f"{run}-replay-{token}"
    started = int(time.time() * 1000)
    proof_path = RUNS / f"{run}-replay-{token}.json"
    proof = {"run": run, "replay_prefix": prefix, "before": before, "status": "started", "sent_event_ids": []}
    save(proof_path, proof)
    for eid, body in sorted(selected.items()):
        event = json.loads(body)
        sqs.send_message(QueueUrl=os.environ["Q"], MessageBody=body, MessageGroupId=event["pnr"],
                         MessageDeduplicationId=str(uuid.uuid4()),
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": f"{prefix}-{event['pnr']}"}})
        proof["sent_event_ids"].append(eid)
        save(proof_path, proof)
        log("replay.sent", prefix, "capstone->sqs", event_id=eid)
    outcomes = wait_for(lambda: replay_outcomes(logs, f"/aws/lambda/{os.environ['FN']}", prefix, started, expected),
                        600, interval=10)
    time.sleep(settle_seconds)
    after = snapshot(ddb, s3, expected)
    proof.update(after=after, observed_event_ids=outcomes, status="UNCHANGED" if before == after else "CHANGED")
    save(proof_path, proof)
    if before != after:
        raise RuntimeError("replay_changed_durable_state")
    log("replay.unchanged", prefix, record_count=len(outcomes))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, type=validate_run)
    parser.add_argument("--settle-seconds", type=int, default=180)
    args = parser.parse_args(argv)
    try:
        if args.settle_seconds < 60:
            raise ValueError("settle_interval_too_short")
        execute(args.run, args.settle_seconds)
        return 0
    except (BotoCoreError, ClientError, ValueError, KeyError, RuntimeError, TimeoutError, OSError) as exc:
        log("replay.failed", args.run, level="ERROR", error_type=type(exc).__name__)
        return 1


if __name__ == "__main__":
    sys.exit(main())
