# Lab 4 · IAM review: least privilege across the estate

Learner: `darshan`  ·  Evidence: `python3 day9/scripts/iam_review.py` output, pasted below the table

For each FINDING the script printed: keep it (and say why "*" or the managed policy is acceptable) or fix it (how).
"It's the default" is not a reason.

| # | Stack / role | Finding | Keep or fix | Why / how |
|---|---|---|---|---|
| 1 | m4 `ProcessorRole` | `AWSLambdaBasicExecutionRole`: `logs:CreateLogGroup`, `CreateLogStream`, `PutLogEvents` on `*` | **Fixed (Lab 4)** | It could create any log group and write to any stream in the account. The stack already creates its log group (`ProcessorLogGroup`, 14 days), so the function only needs `CreateLogStream` + `PutLogEvents` on `!GetAtt ProcessorLogGroup.Arn`. Managed policy removed |
| 2 | m8 `RefundDeciderRole` | `AWSLambdaBasicExecutionRole`: logs on `*` | **Fix (same change)** | Same reasoning: replace with `CreateLogStream` + `PutLogEvents` on the decider's own log group. Not done today: the decider is the given Day 8 code and Lab 4 asks for one fix |
| 3 | m8 `RefundDeciderRole` | `AWSLambdaSQSQueueExecutionRole`: `sqs:ReceiveMessage`, `DeleteMessage`, `GetQueueAttributes` (+ logs) on `*` | **Fix** | The decider reads exactly one queue. Grant those three actions on the refund-events queue ARN only. With `*` a bug or a compromised function could read and delete messages from any queue in the account, including another stack's DLQ |
| 4 | m5 `ExecutionRole` | `AmazonECSTaskExecutionRolePolicy`: ECR pull + logs on `*` | **Fix, partly keep** | Keep `ecr:GetAuthorizationToken` on `*`: it has no resource-level permissions (the script marks the same action OK on the build role). Scope `BatchCheckLayerAvailability`, `GetDownloadUrlForLayer`, `BatchGetImage` to the one repository `accelya-m5-darshan-enrich`, and the logs actions to `/ecs/accelya-m5-darshan-enrich` |
| 5 | m8 `ModelRole` | inline `read-model-pull-image-write-logs`: ECR pull on `*` | **Fix** | The endpoint pulls one AWS-owned image, `683313688378.dkr.ecr.us-east-1.amazonaws.com/sagemaker-scikit-learn:1.2-1-cpu-py3` (`day8/template.yaml:198`). Scope the three pull actions to that repository's ARN; keep `GetAuthorizationToken` on `*` (no resource-level permissions) |

**The one you fixed** (Lab 4 step 3): the role, the policy before, the policy after, and the evidence it still works
(the batch upload processed, `iam_review.py` no longer lists the finding):

- **Role:** `accelya-m4-darshan-processor-role` (`ProcessorRole` in `day4/template.yaml`).
- **Before:** `ManagedPolicyArns: [arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole]`, i.e.
  `logs:CreateLogGroup`, `logs:CreateLogStream`, `logs:PutLogEvents` on `Resource: "*"`.
- **After:** no managed policy; one statement in the `zones` policy:
  `Action: [logs:CreateLogStream, logs:PutLogEvents]`, `Resource: !GetAtt ProcessorLogGroup.Arn`. No
  `CreateLogGroup`: the stack creates the group.
- **Evidence it still works:**
  - `iam_review.py` after the deploy lists `ProcessorRole` with **no managed policy and no FINDING** (4 findings left,
    was 5); both outputs below.
  - `bash day9/scripts/new_stream_check.sh`: `OK: NEW stream 2026/12/09/[$LATEST]10498f456012485c930e0e4024ca10f2 created after the fix (10 s later), and the line is in it: both actions proven`. A NEW stream proves `CreateLogStream`, the line inside it
    proves `PutLogEvents`, and the upload it sent was processed.
  - Windows note: the given script said "NOT PROVEN ... None" twice although the stream was new. The AWS CLI
    auto-paginates `filter-log-events`, so `--output text` printed the stream name and then `None` for the empty
    next page, and that two-line value broke the `describe-log-streams` prefix. I ran it again with a wrapper that
    keeps the first real line (the script itself unchanged), and it passed.

**What a permissions boundary would add here, and who would own it:**
A boundary is a ceiling on what any role in the stack can ever be granted, whatever its own policies say. Here it
would say: roles named `accelya-m*-darshan-*` may only touch resources named `accelya-m*-darshan-*` (and the AWS-owned
model image), and never `iam:*`. Then a mistake like row 3's SQS actions on `*` can't reach outside the estate even
before anyone reviews it. The platform / security team owns the boundary (set once, in the account baseline); the
application team owns the roles inside it. Today every role shows `[no boundary]`.

Before the fix:
```
accelya-m4-darshan: 1 role(s)
  ProcessorRole  (accelya-m4-darshan-processor-role)  assumed by lambda.amazonaws.com  [no boundary]
    managed  AWSLambdaBasicExecutionRole  (AWS-managed: you don't control what it grants, or when it changes)
    FINDING  AWSLambdaBasicExecutionRole: Resource "*" for logs:createloggroup, logs:createlogstream, logs:putlogevents
accelya-m5-darshan: 3 role(s)
  BuildRole  (accelya-m5-darshan-build-role)  assumed by codebuild.amazonaws.com  [no boundary]
    OK       build-and-push: Resource "*" for ecr:getauthorizationtoken (no resource-level permissions exist)
  ExecutionRole  (accelya-m5-darshan-exec-role)  assumed by ecs-tasks.amazonaws.com  [no boundary]
    managed  AmazonECSTaskExecutionRolePolicy  (AWS-managed: you don't control what it grants, or when it changes)
    FINDING  AmazonECSTaskExecutionRolePolicy: Resource "*" for ecr:batchchecklayeravailability, ecr:getdownloadurlforlayer, ecr:batchgetimage, logs:createlogstream, logs:putlogevents
  TaskRole  (accelya-m5-darshan-task-role)  assumed by ecs-tasks.amazonaws.com  [no boundary]
accelya-m8-darshan: 4 role(s)
  ApiSqsRole  (accelya-m8-darshan-api-sqs-role)  assumed by apigateway.amazonaws.com  [no boundary]
  FirehoseRole  (accelya-m8-darshan-firehose-role)  assumed by firehose.amazonaws.com  [no boundary]
  ModelRole  (accelya-m8-darshan-sagemaker-role)  assumed by sagemaker.amazonaws.com  [no boundary]
    FINDING  read-model-pull-image-write-logs: Resource "*" for ecr:batchchecklayeravailability, ecr:getdownloadurlforlayer, ecr:batchgetimage
  RefundDeciderRole  (accelya-m8-darshan-RefundDeciderRole-Am36WW8pu2Sb)  assumed by lambda.amazonaws.com  [no boundary]
    managed  AWSLambdaSQSQueueExecutionRole  (AWS-managed: you don't control what it grants, or when it changes)
    managed  AWSLambdaBasicExecutionRole  (AWS-managed: you don't control what it grants, or when it changes)
    FINDING  AWSLambdaSQSQueueExecutionRole: Resource "*" for sqs:receivemessage, sqs:deletemessage, sqs:getqueueattributes, logs:createloggroup, logs:createlogstream, logs:putlogevents
    FINDING  AWSLambdaBasicExecutionRole: Resource "*" for logs:createloggroup, logs:createlogstream, logs:putlogevents
5 finding(s) to judge. Record each in day9/reviews/m9-iam-review.md: keep (why) or fix (how).
```

After the fix:
```
accelya-m4-darshan: 1 role(s)
  ProcessorRole  (accelya-m4-darshan-processor-role)  assumed by lambda.amazonaws.com  [no boundary]
accelya-m5-darshan: 3 role(s)
  BuildRole  (accelya-m5-darshan-build-role)  assumed by codebuild.amazonaws.com  [no boundary]
    OK       build-and-push: Resource "*" for ecr:getauthorizationtoken (no resource-level permissions exist)
  ExecutionRole  (accelya-m5-darshan-exec-role)  assumed by ecs-tasks.amazonaws.com  [no boundary]
    managed  AmazonECSTaskExecutionRolePolicy  (AWS-managed: you don't control what it grants, or when it changes)
    FINDING  AmazonECSTaskExecutionRolePolicy: Resource "*" for ecr:batchchecklayeravailability, ecr:getdownloadurlforlayer, ecr:batchgetimage, logs:createlogstream, logs:putlogevents
  TaskRole  (accelya-m5-darshan-task-role)  assumed by ecs-tasks.amazonaws.com  [no boundary]
accelya-m8-darshan: 4 role(s)
  ApiSqsRole  (accelya-m8-darshan-api-sqs-role)  assumed by apigateway.amazonaws.com  [no boundary]
  FirehoseRole  (accelya-m8-darshan-firehose-role)  assumed by firehose.amazonaws.com  [no boundary]
  ModelRole  (accelya-m8-darshan-sagemaker-role)  assumed by sagemaker.amazonaws.com  [no boundary]
    FINDING  read-model-pull-image-write-logs: Resource "*" for ecr:batchchecklayeravailability, ecr:getdownloadurlforlayer, ecr:batchgetimage
  RefundDeciderRole  (accelya-m8-darshan-RefundDeciderRole-Am36WW8pu2Sb)  assumed by lambda.amazonaws.com  [no boundary]
    managed  AWSLambdaSQSQueueExecutionRole  (AWS-managed: you don't control what it grants, or when it changes)
    managed  AWSLambdaBasicExecutionRole  (AWS-managed: you don't control what it grants, or when it changes)
    FINDING  AWSLambdaSQSQueueExecutionRole: Resource "*" for sqs:receivemessage, sqs:deletemessage, sqs:getqueueattributes, logs:createloggroup, logs:createlogstream, logs:putlogevents
    FINDING  AWSLambdaBasicExecutionRole: Resource "*" for logs:createloggroup, logs:createlogstream, logs:putlogevents
4 finding(s) to judge. Record each in day9/reviews/m9-iam-review.md: keep (why) or fix (how).
```
