#!/usr/bin/env python3
"""Watch the DLQ for a run's dead letters and LOG each one, metadata only, the first time it's observed.

    python3 day7/scripts/dlq_watch.py $L-d7-002        # polls every 15 s, up to 6 minutes

For each DLQ message whose correlation_id starts with the run id, it writes ONE line to the DLQ observations log group
($OBS, created by the stack) and prints it:
  {"message": "dlq.observed", "correlation_id": …, "message_id": …, "attempt": <receive count>, "boundary":
   "sqs(refund_events_dlq)->observer(dlq_watch)", …}
The body is never read. The line's ts is the FIRST TIME THIS POLL SAW THE MESSAGE IN THE DLQ, not the moment SQS
moved it (SQS publishes no per-message move time); with 15 s polling it is within 15 s of the move.
That line is what trail.py needs for item 6: a per-message, logs-only record that the message reached the DLQ.
Each poll is a receive (visibility 0): the DLQ copy's receive count goes up by one; the source messageId stays.
"""
import datetime as dt
import json
import os
import sys
import time

import boto3

POLL_S, LIMIT_S = 15, 360


def now_iso():
    t = dt.datetime.now(dt.timezone.utc)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    run = sys.argv[1]
    dlq, obs, learner = os.environ.get("DLQ"), os.environ.get("OBS"), os.environ.get("L")
    if not (dlq and obs and learner):
        print("DLQ, OBS and L are not set: source day7/scripts/env.sh <your-id>"); return 2
    sqs, logs = boto3.client("sqs"), boto3.client("logs")
    stream = f"{run}-{int(time.time())}"
    logs.create_log_stream(logGroupName=obs, logStreamName=stream)
    seen, start = set(), time.time()
    while time.time() - start < LIMIT_S:
        r = sqs.receive_message(QueueUrl=dlq, MaxNumberOfMessages=10, VisibilityTimeout=0, WaitTimeSeconds=5,
                                AttributeNames=["All"], MessageAttributeNames=["correlation_id"])
        events = []
        for m in r.get("Messages", []):
            cid = m.get("MessageAttributes", {}).get("correlation_id", {}).get("StringValue", "")
            if not cid.startswith(run) or m["MessageId"] in seen:
                continue
            seen.add(m["MessageId"])
            line = {"ts": now_iso(), "level": "INFO", "service": f"accelya-m7-{learner}-dlq-watch", "correlation_id": cid,
                    "boundary": "sqs(refund_events_dlq)->observer(dlq_watch)", "message": "dlq.observed",
                    "learner_id": learner, "message_id": m["MessageId"],
                    "attempt": int(m["Attributes"]["ApproximateReceiveCount"])}
            events.append({"timestamp": int(time.time() * 1000), "message": json.dumps(line, separators=(",", ":"))})
            print(f"  first observed in DLQ {line['ts']}  message_id {m['MessageId']}  cid {cid}  "
                  f"from {m['Attributes'].get('DeadLetterQueueSourceArn', '?').rsplit(':', 1)[-1]}  (body not read)")
        if events:
            logs.put_log_events(logGroupName=obs, logStreamName=stream, logEvents=events)
            print(f"{len(seen)} dead letter(s) for {run} logged to {obs} as dlq.observed")
            return 0
        time.sleep(POLL_S)
    print(f"no dead letter for {run} after {LIMIT_S} s"); return 1


if __name__ == "__main__":
    sys.exit(main())
