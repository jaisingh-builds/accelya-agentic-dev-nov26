#!/usr/bin/env python3
"""Read (and remove) everything that reached YOUR ops inbox: alarm state changes AND failed-task events.

    python3 day9/scripts/ops_inbox.py          # after source day9/scripts/env.sh <your-id>  (reads $OPS)
One line per message, oldest first. Messages are deleted once printed, so a second read shows only what is new.
"""
import json
import os
import sys

import boto3


def show(body):
    try:
        m = json.loads(body)
    except ValueError:
        return "other  " + body[:120]
    if "AlarmName" in m:
        return (f"alarm  {m['StateChangeTime'][11:19]}Z  {m['AlarmName']}: {m.get('OldStateValue')} -> "
                f"{m.get('NewStateValue')}  ({m.get('NewStateReason', '')[:80]})")
    if m.get("detail-type") == "ECS Task State Change":
        d = m.get("detail", {})
        codes = ",".join(str(c.get("exitCode")) for c in d.get("containers", []))
        env = {e["name"]: e["value"] for o in d.get("overrides", {}).get("containerOverrides", [])
               for e in o.get("environment", [])}
        return (f"task   {m.get('time', '')[11:19]}Z  {d.get('taskDefinitionArn', '').rsplit('/', 1)[-1]}  exit={codes}  "
                f"stopped: {d.get('stoppedReason', '')[:60]}  correlation_id={env.get('CORRELATION_ID', '-')}")
    return "other  " + body[:120]


def main():
    url = os.environ.get("OPS")
    if not url:
        print("OPS is not set: source day9/scripts/env.sh <your-id>", file=sys.stderr); return 2
    sqs, lines = boto3.client("sqs"), []
    while True:
        msgs = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=3,
                                   AttributeNames=["SentTimestamp"]).get("Messages", [])
        if not msgs:
            break
        for m in msgs:
            lines.append((int(m["Attributes"]["SentTimestamp"]), show(m["Body"])))
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
    for _, line in sorted(lines):
        print("  " + line)
    print(f"{len(lines)} message(s) on {url.rsplit('/', 1)[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
