#!/usr/bin/env python3
"""Every alarm of YOUR estate (accelya-m8-<id>-* and accelya-m9-<id>-*) and its state, ALARM first.

    python3 day9/scripts/alarms.py            # after source day9/scripts/env.sh <your-id>
    python3 day9/scripts/alarms.py --history  # plus each alarm's last 3 state changes (when, from -> to)
"""
import os
import sys

import boto3
from datetime import timezone

ORDER = {"ALARM": 0, "INSUFFICIENT_DATA": 1, "OK": 2}


def main():
    learner = os.environ.get("L")
    if not learner:
        print("L is not set: source day9/scripts/env.sh <your-id>", file=sys.stderr); return 2
    cw = boto3.client("cloudwatch")
    alarms = []
    for prefix in (f"accelya-m8-{learner}-", f"accelya-m9-{learner}-"):
        for page in cw.get_paginator("describe_alarms").paginate(AlarmNamePrefix=prefix, AlarmTypes=["MetricAlarm"]):
            alarms += page["MetricAlarms"]
    if not alarms:
        print("no alarms found: is the m8 stack deployed?"); return 1
    alarms.sort(key=lambda a: (ORDER.get(a["StateValue"], 3), a["AlarmName"]))
    for a in alarms:
        since = a["StateUpdatedTimestamp"].astimezone(timezone.utc).strftime("%H:%M:%SZ")
        print(f"  {a['StateValue']:<17} since {since}  {a['AlarmName']}")
        if a["StateValue"] == "ALARM":
            print(f"      {a['StateReason'][:150]}")
        if "--history" in sys.argv:
            h = cw.describe_alarm_history(AlarmName=a["AlarmName"], HistoryItemType="StateUpdate", MaxRecords=3)
            for item in h["AlarmHistoryItems"]:
                print(f"      {item['Timestamp'].astimezone(timezone.utc).strftime('%H:%M:%SZ')}  {item['HistorySummary']}")
    n = sum(a["StateValue"] == "ALARM" for a in alarms)
    print(f"{len(alarms)} alarm(s), {n} in ALARM")
    return 0


if __name__ == "__main__":
    sys.exit(main())
