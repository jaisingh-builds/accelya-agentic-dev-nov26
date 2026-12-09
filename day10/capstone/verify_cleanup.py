import argparse
import hashlib
import json
import os
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError

from capstone_flow import ROOT


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=['before', 'after'], required=True)
    parser.add_argument('--archive', action='store_true')
    args = parser.parse_args()
    if args.archive and args.phase != 'after':
        parser.error('--archive requires --phase after')
    if os.environ.get('AWS_PROFILE') != 'accelya' or os.environ.get('AWS_DEFAULT_REGION') != 'us-east-1':
        raise ValueError('Cleanup verification requires profile accelya and region us-east-1')
    learner = 'akhil'
    prefixes = tuple(f'accelya-m{module}-{learner}' for module in (4, 5, 8, 9, 10))
    databases = tuple(f'accelya_m{module}_{learner}' for module in (4, 5, 8, 9, 10))
    account = boto3.client('sts').get_caller_identity()['Account']
    if account != os.environ['EXPECTED_AWS_ACCOUNT']:
        raise ValueError('AWS account changed; refusing to label cleanup verified')
    report = {'phase': args.phase, 'captured_at': datetime.now(timezone.utc).isoformat(),
              'profile': 'accelya', 'region': 'us-east-1', 'account_matches_expected': True,
              'scope': list(prefixes), 'resources': {}, 'errors': {}}

    def owned(name):
        return any(name == prefix or name.startswith(prefix + '-') for prefix in prefixes)

    def capture(label, service, operation, result, key, match=owned, **kwargs):
        client = boto3.client(service)
        try:
            pages = client.get_paginator(operation).paginate(**kwargs) if client.can_paginate(operation) else [getattr(client, operation)(**kwargs)]
            names = []
            for page in pages:
                for resource in page.get(result, []):
                    name = resource[key] if key else resource
                    if match(name):
                        names.append(name)
            report['resources'][label] = sorted(names)
        except ClientError as error:
            report['errors'][label] = error.response['Error']['Code']

    capture('active_stacks', 'cloudformation', 'describe_stacks', 'Stacks', 'StackName')
    folder = ROOT / 'day10/capstone/artifacts/cleanup-akhil'
    if args.phase == 'before':
        linked = {'endpoints': [], 'endpoint_configs': [], 'models': []}
        types = {'AWS::SageMaker::Endpoint': 'endpoints', 'AWS::SageMaker::EndpointConfig': 'endpoint_configs', 'AWS::SageMaker::Model': 'models'}
        for stack in report['resources']['active_stacks']:
            for page in boto3.client('cloudformation').get_paginator('list_stack_resources').paginate(StackName=stack):
                for resource in page['StackResourceSummaries']:
                    if resource['ResourceType'] in types:
                        linked[types[resource['ResourceType']]].append(resource['PhysicalResourceId'].rsplit('/', 1)[-1])
    else:
        linked = json.loads((folder / 'before.json').read_text())['linked_sagemaker']
    report['linked_sagemaker'] = linked
    capture('buckets', 's3', 'list_buckets', 'Buckets', 'Name')
    capture('functions', 'lambda', 'list_functions', 'Functions', 'FunctionName')
    capture('tables', 'dynamodb', 'list_tables', 'TableNames', None)
    capture('topics', 'sns', 'list_topics', 'Topics', 'TopicArn', lambda name: owned(name.rsplit(':', 1)[-1]))
    for prefix in prefixes:
        capture('queues_' + prefix, 'sqs', 'list_queues', 'QueueUrls', None, lambda name: owned(name.rsplit('/', 1)[-1]), QueueNamePrefix=prefix)
    capture('log_groups', 'logs', 'describe_log_groups', 'logGroups', 'logGroupName',
            lambda name: any(owned(part) for part in name.split('/')))
    capture('roles', 'iam', 'list_roles', 'Roles', 'RoleName')
    capture('customer_policies', 'iam', 'list_policies', 'Policies', 'PolicyName', Scope='Local')
    capture('endpoints', 'sagemaker', 'list_endpoints', 'Endpoints', 'EndpointName', lambda name: owned(name) or name in linked['endpoints'])
    capture('endpoint_configs', 'sagemaker', 'list_endpoint_configs', 'EndpointConfigs', 'EndpointConfigName', lambda name: owned(name) or name in linked['endpoint_configs'])
    capture('models', 'sagemaker', 'list_models', 'Models', 'ModelName', lambda name: owned(name) or name in linked['models'])
    capture('build_projects', 'codebuild', 'list_projects', 'projects', None)
    capture('repositories', 'ecr', 'describe_repositories', 'repositories', 'repositoryName')
    capture('clusters', 'ecs', 'list_clusters', 'clusterArns', None, lambda name: owned(name.rsplit('/', 1)[-1]))
    capture('active_task_definitions', 'ecs', 'list_task_definitions', 'taskDefinitionArns', None,
            lambda name: owned(name.rsplit('/', 1)[-1].rsplit(':', 1)[0]), status='ACTIVE')
    capture('glue_databases', 'glue', 'get_databases', 'DatabaseList', 'Name', lambda name: name in databases)
    capture('workgroups', 'athena', 'list_work_groups', 'WorkGroups', 'Name')
    capture('alarms', 'cloudwatch', 'describe_alarms', 'MetricAlarms', 'AlarmName')
    capture('dashboards', 'cloudwatch', 'list_dashboards', 'DashboardEntries', 'DashboardName')
    capture('event_rules', 'events', 'list_rules', 'Rules', 'Name')
    capture('apis', 'apigateway', 'get_rest_apis', 'items', 'name')
    capture('delivery_streams', 'firehose', 'list_delivery_streams', 'DeliveryStreamNames', None)
    for label, operation, result, key in [('vpcs', 'describe_vpcs', 'Vpcs', 'VpcId'),
                                          ('security_groups', 'describe_security_groups', 'SecurityGroups', 'GroupId'),
                                          ('network_interfaces', 'describe_network_interfaces', 'NetworkInterfaces', 'NetworkInterfaceId')]:
        capture(label, 'ec2', operation, result, key, lambda name: True,
                Filters=[{'Name': 'tag:aws:cloudformation:stack-name', 'Values': list(prefixes)}])
    report['verified_absent'] = not report['errors'] and not any(report['resources'].values())
    folder = ROOT / 'day10/capstone/artifacts/cleanup-akhil'
    folder.mkdir(parents=True, exist_ok=True)
    text = json.dumps(report, indent=2).replace(account, '<account>')
    (folder / f'{args.phase}.json').write_text(text, encoding='utf-8')
    print(text)
    if report['errors'] or args.phase == 'after' and not report['verified_absent']:
        raise AssertionError('Cleanup is not verified: inspect resources and errors')
    if args.archive:
        for label in ('batch', 'container', 'events'):
            source = ROOT / f'day9/runs/cleanup-{label}.log'
            output = source.read_text(encoding='utf-8', errors='replace').replace(account, '<account>')
            (folder / f'cleanup-{label}.txt').write_text(output, encoding='utf-8')
        manifest = {'captured_at': datetime.now(timezone.utc).isoformat(), 'status': 'VERIFIED_ABSENT',
                    'authorization': 'Participant explicitly approved estate/data deletion after being asked; no local git checkout was run',
                    'cleanup_command': 'bash day10/scripts/cleanup_day10.sh akhil',
                    'verification_command': 'python day10/capstone/verify_cleanup.py --phase after --archive',
                    'scope_note': 'Owned m4/m5/m8/m9/m10 estate in us-east-1; m9 was absent before deletion. Shared SAM bootstrap infrastructure and unrelated course branches/files are outside this scope.',
                    'source_sha256': hashlib.sha256((ROOT / 'day10/capstone/verify_cleanup.py').read_bytes()).hexdigest(),
                    'files': {}}
        for name in ('before.json', 'after.json', 'cleanup-batch.txt', 'cleanup-container.txt', 'cleanup-events.txt'):
            content = (folder / name).read_bytes()
            if account.encode() in content:
                raise AssertionError('Unredacted account identifier in cleanup evidence')
            manifest['files'][name] = hashlib.sha256(content).hexdigest()
        (folder / 'MANIFEST.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
        print('ARCHIVED: before/after inventories and three sanitized cleanup logs with SHA256 checksums')


if __name__ == '__main__':
    main()
