import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

from capstone_flow import ROOT


def sanitize(text):
    for name in ('KEY', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN'):
        secret = os.environ.get(name)
        if secret:
            text = text.replace(secret, '<redacted>')
    text = re.sub(r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b', '<redacted-access-key>', text)
    return re.sub(r'\b[0-9]{12}\b', '<account>', text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--peek-review', action='store_true')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z0-9-]+', args.run):
        parser.error('Invalid run identifier')
    folder = ROOT / 'day10/runs' / args.run
    flow = json.loads((folder / 'flow.json').read_text())
    replay = json.loads((folder / 'replay.json').read_text())
    target = ROOT / 'day10/capstone/artifacts' / args.run
    target.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    start = datetime.fromisoformat(flow['date']).replace(tzinfo=timezone.utc)
    minutes = str(math.ceil((now - start).total_seconds() / 60) + 10)
    manifest = {'run': args.run, 'collection_started_at': now.isoformat(),
                'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                'working_tree': subprocess.check_output(['git', 'status', '--short'], cwd=ROOT, text=True).splitlines(),
                'note': 'Recollected historical run evidence; no new business run or replay. Synthetic fixtures and local fake-service tests are labeled separately.',
                'files': {}, 'source_sha256': {}}
    sources = sorted((ROOT / 'day10/capstone').glob('*.py')) + sorted((ROOT / 'day10/capstone/sql').glob('*.sql'))
    for source in sources:
        manifest['source_sha256'][source.relative_to(ROOT).as_posix()] = hashlib.sha256(source.read_bytes()).hexdigest()

    def save(name, command, output, exit_code=0, expected_failure=False):
        text = sanitize('$ ' + command + '\n' + output.rstrip() + f'\n\n[exit {exit_code}]\n')
        (target / name).write_text(text, encoding='utf-8')
        if expected_failure:
            status = 'EXPECTED_FAILURE' if exit_code and 'INVALID_CAST_ARGUMENT' in output else 'FAILED'
        else:
            status = 'OK' if exit_code == 0 else 'FAILED'
        manifest['files'][name] = {'command': command, 'exit': exit_code, 'status': status,
                                    'sha256': hashlib.sha256((target / name).read_bytes()).hexdigest(),
                                    'captured_at': datetime.now(timezone.utc).isoformat()}
        print(f'{name}: {status}', flush=True)
        (target / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')

    def command(name, argv, environment=None, expected_failure=False):
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True,
                                env={**os.environ, **(environment or {})}, timeout=1200)
        save(name, ' '.join(argv), result.stdout + result.stderr, result.returncode, expected_failure)

    python = sys.executable
    command('01_alarms.txt', [python, 'day9/scripts/alarms.py'])
    for name, prefix in [('02_trace_run.txt', args.run), ('03_trace_pnr.txt', args.run + '-5W77ZV'),
                         ('04_trace_replay.txt', replay['replay_correlation'])]:
        command(name, [python, 'day9/scripts/insights.py', 'trace', minutes, '--run', prefix])
    for path in sorted((ROOT / 'day10/capstone/sql').glob('*.sql')):
        command('query_' + path.stem + '.txt', [python, 'day10/scripts/athena10.py', str(path.relative_to(ROOT)), '--run', args.run])
    command('10_helper_tests.txt', [python, 'day10/capstone/test_capstone.py'])
    command('11_determinism.txt', [python, 'day10/tests/run_tests.py'])
    command('12_golden_tests.txt', [python, 'day8/tests/run_tests.py'])
    command('13_simulated_failure_tests.txt', [python, '-m', 'unittest', 'discover', '-s', 'day8/tests', '-p', 'test_handler.py', '-v'])
    command('14_settlement_regressions.txt', [python, 'day10/capstone/test_settlement.py'])
    command('15_original_sql_expected_failure.txt', [python, 'day10/capstone/test_settlement.py'],
            environment={'SETTLEMENT_SQL_REF': 'ac781f3'}, expected_failure=True)
    command('16_verified_run.txt', [python, 'day10/capstone/verify.py', '--run', args.run, '--phase', 'after'])
    save('17_original_replay_report.txt', 'recorded replay report from original local run (not replayed during collection)', json.dumps(replay, indent=2))
    save('18_original_flow_summary.txt', 'recorded flow summary (stored decision bodies excluded)', json.dumps({
        key: flow[key] for key in ('run', 'date', 'csv', 'manifest', 'task', 'task_exit', 'api_statuses', 'event_ids', 'tickets', 'pnrs')}, indent=2))
    logs, sqs = boto3.client('logs'), boto3.client('sqs')
    raw = []
    for page in logs.get_paginator('filter_log_events').paginate(logGroupName=os.environ['LG'], startTime=int(start.timestamp() * 1000),
                                                                filterPattern='"' + args.run + '"'):
        raw.extend(e['message'] for e in page.get('events', []))
    checked = subprocess.run([python, 'day2/scripts/check_logs.py', '-'], cwd=ROOT, input='\n'.join(raw), capture_output=True, text=True)
    exit_code = checked.returncode if raw else 2
    save('19_live_logging_contract.txt', 'CloudWatch filter_log_events(run prefix) -> day2/scripts/check_logs.py -',
         f'input_application_candidates={len(raw)}\n' + checked.stdout + checked.stderr, exit_code)
    queues = {}
    for label, queue in [('source', os.environ['Q']), ('dead_letter', os.environ['DLQ']), ('review', os.environ['INBOX'])]:
        queues[label] = {'queue': queue.rsplit('/', 1)[-1], 'attributes': sqs.get_queue_attributes(QueueUrl=queue,
                         AttributeNames=['ApproximateNumberOfMessages', 'ApproximateNumberOfMessagesNotVisible'])['Attributes']}
    save('20_queue_snapshot.txt', 'sqs:GetQueueAttributes (no message deletion)', json.dumps(queues, indent=2))
    sns, cloudwatch = boto3.client('sns'), boto3.client('cloudwatch')
    topic = os.environ['TOPIC'].replace('ops-alerts', 'refund-notifications')
    subscriptions = []
    for page in sns.get_paginator('list_subscriptions_by_topic').paginate(TopicArn=topic):
        for subscription in page['Subscriptions']:
            if subscription['Endpoint'].endswith('review-inbox'):
                attrs = sns.get_subscription_attributes(SubscriptionArn=subscription['SubscriptionArn'])['Attributes']
                subscriptions.append({'endpoint': subscription['Endpoint'].rsplit(':', 1)[-1], 'filter': attrs.get('FilterPolicy')})
    inbox = {'subscriptions': subscriptions, 'metrics_are_aggregate_not_proof_of_human_resolution': True, 'metrics': {}}
    for namespace, metric, dimension, value in [
            ('AWS/SNS', 'NumberOfMessagesPublished', 'TopicName', topic.rsplit(':', 1)[-1]),
            ('AWS/SQS', 'NumberOfMessagesSent', 'QueueName', os.environ['INBOX'].rsplit('/', 1)[-1])]:
        points = cloudwatch.get_metric_statistics(Namespace=namespace, MetricName=metric, Dimensions=[{'Name': dimension, 'Value': value}],
                                                  StartTime=start, EndTime=now, Period=300, Statistics=['Sum'])['Datapoints']
        inbox['metrics'][metric] = [{'timestamp': p['Timestamp'].astimezone(timezone.utc).isoformat(), 'sum': p['Sum']} for p in sorted(points, key=lambda p: p['Timestamp'])]
    if args.peek_review:
        received = sqs.receive_message(QueueUrl=os.environ['INBOX'], MaxNumberOfMessages=10, VisibilityTimeout=0,
                                       MessageSystemAttributeNames=['All'])
        inbox['peek_method'] = 'VisibilityTimeout=0; no delete; receive counters may increment; body never persisted'
        inbox['matching_notifications'] = []
        inbox['peek_delivery_sample_count'] = len(received.get('Messages', []))
        seen = set()
        for notification in received.get('Messages', []):
            if notification['MessageId'] in seen:
                continue
            seen.add(notification['MessageId'])
            body = json.loads(notification['Body'])
            if 'Message' in body:
                body = json.loads(body['Message'])
            if str(body.get('correlation_id', '')).startswith(args.run + '-'):
                inbox['matching_notifications'].append({'sqs_message_id': notification['MessageId'],
                    **{key: body.get(key) for key in ('event_id', 'correlation_id', 'decision', 'refund_rule_id', 'pnr')}})
    save('21_review_channel.txt', 'SNS subscription + CloudWatch delivery metrics; optional zero-visibility peek, never delete', json.dumps(inbox, indent=2))
    iam = boto3.client('iam')
    permissions = {}
    for role in [f'accelya-m4-{os.environ["L"]}-processor-role', f'accelya-m8-{os.environ["L"]}-api-sqs-role']:
        attached = iam.list_attached_role_policies(RoleName=role)['AttachedPolicies']
        policies = iam.list_role_policies(RoleName=role)['PolicyNames']
        permissions[role] = {'managed': [p['PolicyName'] for p in attached],
                             'inline': {name: iam.get_role_policy(RoleName=role, PolicyName=name)['PolicyDocument'] for name in policies}}
    save('22_live_permission_audit.txt', 'iam:ListAttachedRolePolicies/ListRolePolicies/GetRolePolicy (read only)', json.dumps(permissions, indent=2))
    excerpt = target / '23_ai_excerpt.txt'
    text = excerpt.read_text(encoding='utf-8')
    manifest['files'][excerpt.name] = {'status': 'CURATED_EXCERPT', 'sha256': hashlib.sha256(excerpt.read_bytes()).hexdigest(),
                                      'source': 'selected authentic session excerpts, not a complete transcript'}
    for name, report_path in [('24_live_failure_probe.txt', ROOT / 'day10/runs/failure-probe.json'),
                              ('25_batch_logging_hardening.txt', ROOT / 'day10/runs/batch-logging-verification.json')]:
        report = json.loads(report_path.read_text())
        save(name, 'recorded live verification report; see its timestamps and reproducible capstone script',
             json.dumps(report, indent=2), 0 if report.get('verified') else 2)
    manifest['source_snapshot_unchanged'] = all(hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == digest
                                               for path, digest in manifest['source_sha256'].items())
    manifest['collection_finished_at'] = datetime.now(timezone.utc).isoformat()
    manifest['status'] = 'CAPTURED' if manifest['source_snapshot_unchanged'] and all(
        r['status'] in ('OK', 'EXPECTED_FAILURE', 'CURATED_EXCERPT') for r in manifest['files'].values()) else 'HAS_FAILURES'
    (target / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(manifest['status'], flush=True)
    if manifest['status'] != 'CAPTURED':
        raise RuntimeError('Evidence contains failed captures; inspect the manifest')


if __name__ == '__main__':
    main()
