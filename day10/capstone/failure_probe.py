import json
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import boto3
import fastjsonschema

from capstone_flow import ROOT


def counts(sqs, queue):
    return sqs.get_queue_attributes(QueueUrl=queue, AttributeNames=[
        'ApproximateNumberOfMessages', 'ApproximateNumberOfMessagesNotVisible'])['Attributes']


def main():
    sqs, logs = boto3.client('sqs'), boto3.client('logs')
    source, dlq = os.environ['Q'], os.environ['DLQ']
    initial = {'source': counts(sqs, source), 'dlq': counts(sqs, dlq)}
    if any(int(n) for values in initial.values() for n in values.values()):
        raise ValueError('Probe requires initially empty source and dead-letter queues')
    settings = sqs.get_queue_attributes(QueueUrl=source, AttributeNames=['RedrivePolicy', 'VisibilityTimeout'])['Attributes']
    receives = int(json.loads(settings['RedrivePolicy'])['maxReceiveCount'])
    visibility = int(settings['VisibilityTimeout'])
    booking = json.loads((ROOT / 'day8/src/decider/ref/bookings.json').read_text())['bookings']
    missing = '098-9900000001'
    if missing in booking:
        raise ValueError('Probe ticket must not exist in reference bookings')
    now = datetime.now(timezone.utc)
    run = 'akhil-d10-fault-' + now.strftime('%Y%m%d%H%M%S')
    event = dict(next(b for b in booking.values() if b['airline_code'] == 'AI'),
                 event_id=run, ticket_number=missing, pnr='PZN9A1', event_type='cancellation', schema_version='1.0',
                 journey_date=(now + timedelta(days=20)).strftime('%Y-%m-%d'), departure_status='scheduled',
                 no_show_flag=False, cancellation_timestamp=now.strftime('%Y-%m-%dT%H:%M:%SZ'))
    fastjsonschema.compile(json.loads((ROOT / 'day8/src/decider/schemas/cancellation-event.v1.json').read_text()))(event)
    started = int(time.time() * 1000)
    response = sqs.send_message(QueueUrl=source, MessageBody=json.dumps(event), MessageGroupId=event['pnr'],
                                MessageDeduplicationId=uuid.uuid4().hex,
                                MessageAttributes={'correlation_id': {'DataType': 'String', 'StringValue': run}})
    message_id = response['MessageId']
    report = {'kind': 'live synthetic missing-booking probe, not the assessed run', 'correlation_id': run,
              'event_id': run, 'message_id': message_id, 'initial': initial,
              'max_receive_count': receives, 'visibility_seconds': visibility,
              'disposition': 'Synthetic poison retained for investigation; no delete, purge or redrive authorized'}
    path = ROOT / 'day10/runs/failure-probe.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2))
    print(f'Sent one synthetic missing-booking probe: {run}; message_id={message_id}', flush=True)
    deadline = time.monotonic() + (receives + 2) * visibility + 300
    while time.monotonic() < deadline:
        trail = []
        for page in logs.get_paginator('filter_log_events').paginate(
                logGroupName=os.environ['LG'], startTime=started, filterPattern='"' + run + '"'):
            for entry in page.get('events', []):
                line = json.loads(entry['message'])
                if line.get('message') in ('event.retrying', 'event.dead_lettering'):
                    trail.append({k: line[k] for k in ('ts', 'message', 'event_id', 'message_id', 'correlation_id',
                                                     'attempt', 'error_type', 'error_code', 'boundary', 'code_version') if k in line})
        report['trail'] = trail
        report['current'] = {'source': counts(sqs, source), 'dlq': counts(sqs, dlq)}
        if any(r['message'] == 'event.dead_lettering' for r in trail) and int(report['current']['dlq']['ApproximateNumberOfMessages']):
            received = sqs.receive_message(QueueUrl=dlq, MaxNumberOfMessages=1, VisibilityTimeout=0,
                                           MessageSystemAttributeNames=['All'], MessageAttributeNames=['All'])
            for parked in received.get('Messages', []):
                if parked['MessageId'] == message_id:
                    report['dlq_observation'] = {'message_id': parked['MessageId'], 'observed_at': datetime.now(timezone.utc).isoformat(),
                                                  'method': 'SQS receive metadata only, VisibilityTimeout=0, no delete',
                                                  'attributes': parked.get('Attributes', {})}
                    attempts = {r.get('attempt') for r in trail}
                    report['verified'] = len(trail) == receives and attempts == set(range(1, receives + 1))
                    path.write_text(json.dumps(report, indent=2))
                    print(json.dumps(report, indent=2), flush=True)
                    if not report['verified']:
                        raise AssertionError('DLQ reached but retry trail is incomplete')
                    return
        path.write_text(json.dumps(report, indent=2))
        time.sleep(15)
    raise TimeoutError('Probe trail incomplete; retained report includes message identity and disposition')


if __name__ == '__main__':
    main()
