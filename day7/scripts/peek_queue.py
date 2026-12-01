#!/usr/bin/env python3
"""Look at up to 10 messages on a queue WITHOUT deleting them and WITHOUT reading the body: message id, group,
receive count, first-receive time and correlation_id. That's all on-call needs to start the dead-letter trail.

    python3 day7/scripts/peek_queue.py $DLQ
Each peek is a receive: it adds 1 to ApproximateReceiveCount. A DLQ message keeps its source messageId.
"""
import sys
import time

import boto3


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    r = boto3.client("sqs").receive_message(QueueUrl=sys.argv[1], MaxNumberOfMessages=10, VisibilityTimeout=0,
                                            WaitTimeSeconds=2, AttributeNames=["All"], MessageAttributeNames=["All"])
    msgs = r.get("Messages", [])
    for m in msgs:
        a = m["Attributes"]
        first = a.get("ApproximateFirstReceiveTimestamp")
        first = time.strftime("%H:%M:%SZ", time.gmtime(int(first) / 1000)) if first else "-"
        src = a.get("DeadLetterQueueSourceArn", "")
        print(f"  message_id {m['MessageId']}  group {a.get('MessageGroupId', '-'):<7} receives {a['ApproximateReceiveCount']:<3}"
              f" first {first}  cid {m.get('MessageAttributes', {}).get('correlation_id', {}).get('StringValue', '-')}"
              + (f"  dead-lettered from {src.rsplit(':', 1)[-1]}" if src else ""))
    print(f"{len(msgs)} message(s) seen on {sys.argv[1].rsplit('/', 1)[-1]} (bodies not read)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
