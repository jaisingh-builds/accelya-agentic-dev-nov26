import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import boto3

from capstone_flow import ROOT, wait_for


def main():
    iam, logs, client = boto3.client('iam'), boto3.client('logs'), boto3.client('lambda')
    role = f'accelya-m4-{os.environ["L"]}-processor-role'
    attached = iam.list_attached_role_policies(RoleName=role)['AttachedPolicies']
    if attached:
        raise AssertionError('Batch role still has managed policies attached')
    policy = iam.get_role_policy(RoleName=role, PolicyName='own-log-streams')['PolicyDocument']
    statement = policy['Statement'][0]
    if set(statement['Action']) != {'logs:CreateLogStream', 'logs:PutLogEvents'} or statement['Resource'] == '*':
        raise AssertionError('Batch logging actions are not scoped')
    stack = boto3.client('cloudformation').describe_stacks(StackName=f'accelya-m4-{os.environ["L"]}')['Stacks'][0]
    if stack['StackStatus'] != 'UPDATE_COMPLETE':
        raise AssertionError('Logging hardening stack update is not complete')
    updated = stack['LastUpdatedTime']
    started = int(updated.timestamp() * 1000)

    def invoke(_):
        response = client.invoke(FunctionName=os.environ['FN4'], Payload=b'{"Records":[]}', LogType='Tail')
        if response.get('FunctionError'):
            raise AssertionError('Empty-batch invocation failed')
        response['Payload'].read()
        return response['StatusCode']

    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(invoke, range(4)))

    def fresh_streams():
        streams = logs.describe_log_streams(logGroupName=os.environ['LG4'], orderBy='LastEventTime', descending=True, limit=20)['logStreams']
        found = []
        for stream in streams:
            if stream.get('creationTime', 0) >= started:
                page = logs.get_log_events(logGroupName=os.environ['LG4'], logStreamName=stream['logStreamName'], startTime=started)
                if page.get('events'):
                    found.append({'name': stream['logStreamName'], 'creation_time': stream['creationTime'],
                                  'event_count': len(page['events'])})
        return found

    streams = wait_for(fresh_streams, seconds=180)
    report = {'verified_at': datetime.now(timezone.utc).isoformat(), 'role': role, 'managed_policies': [],
              'stack_updated_at': updated.astimezone(timezone.utc).isoformat(),
              'verification_window': 'streams created since the completed stack update, including earlier verification attempts',
              'logging_policy': policy, 'empty_batch_invocations': statuses, 'fresh_log_streams': streams,
              'scope': 'm4 processor logging only; platform log delivery from empty Records invocations, no ticket upload',
              'verified': True}
    (ROOT / 'day10/runs/batch-logging-verification.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
