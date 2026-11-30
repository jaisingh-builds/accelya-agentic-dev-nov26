#!/usr/bin/env python3
"""Look at up to 10 messages on a queue WITHOUT deleting them (visibility timeout 0): group, receive count,
correlation_id, event_id and schema_version. Usage:  python3 day6/scripts/peek_queue.py $DLQ
Each peek is a receive: it adds 1 to ApproximateReceiveCount.
"""
import json
import sys

import boto3


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    r = boto3.client("sqs").receive_message(QueueUrl=sys.argv[1], MaxNumberOfMessages=10, VisibilityTimeout=0,
                                            WaitTimeSeconds=2, AttributeNames=["All"], MessageAttributeNames=["All"])
    msgs = r.get("Messages", [])
    for m in msgs:
        try:
            b = json.loads(m["Body"])
        except ValueError:
            b = {}
        print(f"  group {m['Attributes'].get('MessageGroupId', '-'):<8} receives {m['Attributes']['ApproximateReceiveCount']:<3}"
              f" cid {m.get('MessageAttributes', {}).get('correlation_id', {}).get('StringValue', '-'):<24}"
              f" {b.get('event_id', '?'):<16} schema {b.get('schema_version', '?')}")
    print(f"{len(msgs)} message(s) seen on {sys.argv[1].rsplit('/', 1)[-1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
