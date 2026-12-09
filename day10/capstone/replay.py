import argparse
import gzip
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path

import boto3

from capstone_flow import ROOT, scan, wait_for


def archive_events(s3, bucket, run):
    events = {}
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix='archive/'):
        for entry in page.get('Contents', []):
            raw = s3.get_object(Bucket=bucket, Key=entry['Key'])['Body'].read()
            if raw.startswith(b'\x1f\x8b'):
                raw = gzip.decompress(raw)
            for line in raw.splitlines():
                archived = json.loads(line)
                if archived.get('correlation_id', '').startswith(run + '-'):
                    body = archived['body']
                    event = json.loads(body)
                    previous = events.get(event['event_id'])
                    if previous and json.loads(previous) != event:
                        raise ValueError('Archive contains conflicting event bodies')
                    events[event['event_id']] = body
    return events


def fingerprint(s3):
    result = {}
    for label, table in [('idempotency', os.environ['IDEM']), ('tickets', os.environ['TICKETS'])]:
        rows = sorted(json.dumps(r, sort_keys=True, separators=(',', ':')) for r in scan(table))
        result[label] = {'count': len(rows), 'sha256': hashlib.sha256('\n'.join(rows).encode()).hexdigest()}
    objects = []
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=os.environ['B'], Prefix='decisions/'):
        for entry in page.get('Contents', []):
            body = s3.get_object(Bucket=os.environ['B'], Key=entry['Key'])['Body'].read()
            objects.append((entry['Key'], hashlib.sha256(body).hexdigest()))
    result['decisions'] = {'objects': len(objects), 'sha256': hashlib.sha256(json.dumps(sorted(objects)).encode()).hexdigest()}
    return result


def outcomes(logs, correlation, started):
    rows, args = {}, {}
    while True:
        response = logs.filter_log_events(logGroupName=os.environ['LG'], startTime=started,
                                         filterPattern='"' + correlation + '"', **args)
        for entry in response.get('events', []):
            line = json.loads(entry['message'])
            if line.get('correlation_id', '').startswith(correlation + '-') and line.get('message') == 'refund.duplicate_skipped':
                rows[line['event_id']] = {k: line[k] for k in ('ts', 'message', 'event_id', 'correlation_id', 'message_id')}
        token = response.get('nextToken')
        if not token or token == args.get('nextToken'):
            return rows
        args['nextToken'] = token


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.run):
        parser.error('Invalid run identifier')
    folder = ROOT / 'day10/runs' / args.run
    flow = json.loads((folder / 'flow.json').read_text())
    expected = set(flow['event_ids'])
    s3, sqs, logs = boto3.client('s3'), boto3.client('sqs'), boto3.client('logs')
    events = archive_events(s3, os.environ['B'], args.run)
    if set(events) != expected:
        raise ValueError('Archive does not yet contain exactly the six expected events')
    before = fingerprint(s3)
    time.sleep(65)
    if before != fingerprint(s3):
        raise ValueError('Downstream is not stable before replay; allow Firehose to flush')
    correlation = f'{args.run}-replay-{uuid.uuid4().hex[:8]}'
    started = int(time.time() * 1000)
    for event_id, body in sorted(events.items()):
        event = json.loads(body)
        sqs.send_message(QueueUrl=os.environ['Q'], MessageBody=body, MessageGroupId=event['pnr'],
                         MessageDeduplicationId=uuid.uuid4().hex,
                         MessageAttributes={'correlation_id': {'DataType': 'String', 'StringValue': f'{correlation}-{event["pnr"]}'}})
    print(f'Replayed {len(events)} original archived bodies with new FIFO deduplication identifiers', flush=True)
    observed = wait_for(lambda: (r if set(r := outcomes(logs, correlation, started)) == expected else None))
    time.sleep(90)
    after = fingerprint(s3)
    evidence = {'run': args.run, 'replay_correlation': correlation, 'sent': sorted(events),
                'outcomes': [observed[k] for k in sorted(observed)], 'before': before, 'after': after,
                'verdict': 'UNCHANGED' if before == after else 'CHANGED'}
    (folder / 'replay.json').write_text(json.dumps(evidence, indent=2))
    print(json.dumps(evidence, indent=2))
    if before != after:
        raise RuntimeError('Replay changed downstream state')


if __name__ == '__main__':
    main()
