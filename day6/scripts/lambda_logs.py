#!/usr/bin/env python3
"""Print the consumer's raw log messages (all streams, in time order), one per line, for the last N minutes.

Usage (from the repo root, after source day6/scripts/env.sh <id>):
    python3 day6/scripts/lambda_logs.py 15 | python3 day2/scripts/check_logs.py -
    python3 day6/scripts/lambda_logs.py 15 | grep '"message":"event.accepted"' | grep -c "$L-d6-001"
Raw messages: no timestamp prefix. Lambda platform lines (START/END/REPORT) are printed too; check_logs.py skips them.
"""
import os
import sys
import time

import boto3


def main():
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 15
    lg = os.environ.get("LG")
    if not lg:
        print("LG is not set: source day6/scripts/env.sh <your-id>", file=sys.stderr); return 2
    logs = boto3.client("logs")
    events, kw = [], {"logGroupName": lg, "startTime": int((time.time() - minutes * 60) * 1000)}
    while True:
        page = logs.filter_log_events(**kw)
        events += page["events"]
        if "nextToken" not in page:
            break
        kw["nextToken"] = page["nextToken"]
    for e in sorted(events, key=lambda e: (e["timestamp"], e["ingestionTime"], e["eventId"])):
        print(e["message"].rstrip("\n"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
