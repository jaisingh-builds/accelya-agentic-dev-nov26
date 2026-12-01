#!/usr/bin/env python3
"""Read (and remove) what reached an inbox queue: the MANUAL_REVIEW notifications, or the ops alerts.

    python3 day7/scripts/inbox.py $INBOX     # reviewer view (H1): decision, rule, event_id, correlation_id, masked PNR
    python3 day7/scripts/inbox.py $OPS       # on-call view: alarm name, new state, reason
Messages are deleted once printed, so a second read shows only what arrived since.
"""
import json
import sys

import boto3


def show(body):
    try:
        m = json.loads(body)
    except ValueError:
        return body[:120]
    if "AlarmName" in m:
        return f"{m['AlarmName']}: {m.get('OldStateValue')} -> {m.get('NewStateValue')}  ({m.get('NewStateReason', '')[:90]})"
    return "  ".join(f"{k}={m[k]}" for k in ("decision", "refund_rule_id", "event_id", "correlation_id", "pnr") if k in m)


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    sqs, url, n = boto3.client("sqs"), sys.argv[1], 0
    while True:
        r = sqs.receive_message(QueueUrl=url, MaxNumberOfMessages=10, WaitTimeSeconds=3)
        msgs = r.get("Messages", [])
        if not msgs:
            break
        for m in msgs:
            print("  " + show(m["Body"]))
            sqs.delete_message(QueueUrl=url, ReceiptHandle=m["ReceiptHandle"])
            n += 1
    print(f"{n} message(s) on {url.rsplit('/', 1)[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
