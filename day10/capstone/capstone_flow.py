import argparse
import csv
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'day4/src/processor'))
from validator import classify, load_ref, load_rules


def scan(table):
    client, rows, args = boto3.client('dynamodb'), [], {}
    while True:
        page = client.scan(TableName=table, **args)
        rows.extend(page['Items'])
        if 'LastEvaluatedKey' not in page:
            return rows
        args['ExclusiveStartKey'] = page['LastEvaluatedKey']


def wait_for(check, seconds=600):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(5)
    raise TimeoutError('Capstone stage did not complete within its deadline')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.run):
        parser.error('run must contain lowercase letters, digits and hyphens')
    env = os.environ
    for name in ('B4', 'B5', 'CL5', 'TD5', 'SUBNET5', 'SG5', 'API', 'KEY', 'IDEM', 'TICKETS', 'EP'):
        if not env.get(name) or env[name] == 'none':
            raise ValueError(f'Missing deployed prerequisite: {name}')
    folder = ROOT / 'day10/runs' / args.run
    folder.mkdir(parents=True, exist_ok=True)
    if (folder / 'flow.json').exists():
        raise ValueError('Run already has evidence; choose a new run identifier')
    bookings = json.loads((ROOT / 'day8/src/decider/ref/bookings.json').read_text())['bookings']
    used = {r['ticket_number']['S'] for r in scan(env['TICKETS'])}
    today = datetime.now(timezone.utc).date()
    candidates = [(t, b) for t, b in bookings.items() if b['airline_code'] == 'AI' and t not in used
                  and b['journey_date'] > today.isoformat() and b['fare_class'] in 'YBMJCDKLQV']
    high = sorted((p for p in candidates if Decimal(p[1]['fare_amount']) >= 50000 and p[1]['fare_class'] in 'YBMJCD'))
    low = sorted((p for p in candidates if Decimal(p[1]['fare_amount']) < 50000))
    picks, pnrs = [], set()
    for ticket, booking in high[:1] + low:
        if booking['pnr'] not in pnrs:
            picks.append((ticket, booking))
            pnrs.add(booking['pnr'])
        if len(picks) == 6:
            break
    if len(picks) != 6 or not any(Decimal(b['fare_amount']) >= 50000 and b['fare_class'] in 'YBMJCD' for _, b in picks):
        raise ValueError('Need six fresh future AI tickets including a high-value full-refund fare')
    header = ['pnr', 'ticket_number', 'airline_code', 'fare_class', 'od_pair', 'issue_date', 'fare_amount', 'currency', 'agency_iata']
    rows = [dict(b, ticket_number=t, issue_date=today.isoformat(), agency_iata='12345678') for t, b in picks]
    rows = [{k: b[k] for k in header} for b in rows]
    file_rules, rules, _ = load_rules(ROOT / 'day4/src/processor/rules/validation_rules.json')
    ref, _ = load_ref(ROOT / 'day4/src/processor/rules/ref')
    file_result, results = classify(today, header, rows, file_rules, rules, ref)
    if file_result['route'] == 'quarantine' or any(r['route'] != 'validated' for r in results):
        raise ValueError('Local Module 4 validation did not accept all six tickets')
    name = f'ticket_issue_AI_{today}_{args.run}.csv'
    csv_path = folder / name
    with csv_path.open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)
    s3 = boto3.client('s3')
    s3.upload_file(str(csv_path), env['B4'], f'raw/{name}', ExtraArgs={'Metadata': {'correlation-id': f'{args.run}-batch'}})
    manifest_key = f'manifests/business_date={today}/{name}.manifest.json'

    def manifest_ready():
        try:
            return json.loads(s3.get_object(Bucket=env['B4'], Key=manifest_key)['Body'].read())
        except ClientError as error:
            if error.response['Error']['Code'] == 'NoSuchKey':
                return None
            raise

    manifest = wait_for(manifest_ready)
    if not manifest['balanced'] or manifest['validated'] != 6 or manifest['quarantined']:
        raise ValueError('Manifest does not prove six validated tickets')
    print('Module 4: six tickets validated; manifest balanced', flush=True)
    validated_key = f'validated/business_date={today}/{name}'
    s3.copy_object(Bucket=env['B5'], Key=validated_key, CopySource={'Bucket': env['B4'], 'Key': validated_key})
    ecs = boto3.client('ecs')
    response = ecs.run_task(cluster=env['CL5'], taskDefinition=env['TD5'], launchType='FARGATE',
                            networkConfiguration={'awsvpcConfiguration': {'subnets': [env['SUBNET5']], 'securityGroups': [env['SG5']], 'assignPublicIp': 'ENABLED'}},
                            overrides={'containerOverrides': [{'name': 'enrich', 'environment': [{'name': 'CORRELATION_ID', 'value': f'{args.run}-job'}]}]})
    if response.get('failures'):
        raise RuntimeError('Fargate rejected the task')
    task = response['tasks'][0]['taskArn']
    ecs.get_waiter('tasks_stopped').wait(cluster=env['CL5'], tasks=[task], WaiterConfig={'Delay': 10, 'MaxAttempts': 90})
    task_state = ecs.describe_tasks(cluster=env['CL5'], tasks=[task])['tasks'][0]
    if not task_state['containers'] or any(c.get('exitCode') != 0 for c in task_state['containers']):
        raise RuntimeError('Fargate did not exit successfully')
    print('Module 5: enrich task STOPPED, exit 0', flush=True)
    subprocess.run([sys.executable, str(ROOT / 'day8/scripts/invoke_model.py'), '--warm'], check=True)
    events, statuses = [], []
    for ticket, booking in picks:
        departure = datetime.fromisoformat(booking['journey_date']).replace(tzinfo=timezone.utc)
        event = dict(booking, ticket_number=ticket, event_id=f'{args.run}-{ticket.replace("-", "")}-01', event_type='cancellation',
                     schema_version='1.0', departure_status='scheduled', no_show_flag=False,
                     cancellation_timestamp=(departure - timedelta(days=10)).strftime('%Y-%m-%dT%H:%M:%SZ'),
                     passenger_name='Synthetic Passenger', contact_email='passenger@example.com')
        events.append(event)
    (folder / 'events.json').write_text(json.dumps(events, indent=2))
    for event in events:
        request = urllib.request.Request(env['API'], data=json.dumps(event).encode(), method='POST', headers={
            'Content-Type': 'application/json', 'x-api-key': env['KEY'], 'X-Correlation-Id': f'{args.run}-{event["pnr"]}'})
        with urllib.request.urlopen(request, timeout=30) as response:
            statuses.append(response.status)
        print(f'API accepted {event["event_id"]}: HTTP {statuses[-1]}', flush=True)
    expected = {e['event_id'] for e in events}

    def decided():
        records = [r for r in scan(env['IDEM']) if r['event_id']['S'] in expected]
        return records if len(records) == 6 and all(r.get('emitted', {}).get('BOOL') for r in records) else None

    stored = wait_for(decided)
    evidence = {'run': args.run, 'date': str(today), 'csv': name, 'manifest': manifest,
                'task': task.rsplit('/', 1)[-1], 'task_exit': 0, 'api_statuses': statuses,
                'event_ids': sorted(expected), 'tickets': [t for t, _ in picks], 'pnrs': [b['pnr'] for _, b in picks],
                'stored': stored}
    (folder / 'flow.json').write_text(json.dumps(evidence, indent=2))
    print('Six stored decisions, all emitted; evidence saved locally', flush=True)


if __name__ == '__main__':
    main()
