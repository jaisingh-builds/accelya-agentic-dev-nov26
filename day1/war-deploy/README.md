# Deploy a WAR to Elastic Beanstalk (Tomcat + Corretto 17)

`S3 (your WAR) -> Elastic Beanstalk application version -> 1 EC2 instance running Tomcat -> CloudWatch Logs`

All commands are for **cmd**, run from the repo root, profile `accelya` (standard sandbox).

## 0. Check the WAR fits the platform
- Built for **JDK 17 or lower** (class version <= 61).
- **Tomcat 10+ = `jakarta.*`** servlet API. A WAR using `javax.servlet.*` needs a **Tomcat 9** platform.
- Beanstalk deploys a WAR at context `/` (ROOT) - rename it `ROOT.war` if your app expects root.

## 1. Pick the platform name
```
aws elasticbeanstalk list-available-solution-stacks --profile accelya --region us-east-1 --query "SolutionStacks[?contains(@,'Tomcat') && contains(@,'Corretto 17')]" --output table
```
Copy one full line, e.g. `64bit Amazon Linux 2023 v5.x.x running Tomcat 10 (Corretto 17)`.

## 2. Upload the WAR to your bucket (the one from day1\s3bucket)
```
aws s3 cp C:\path\to\app.war s3://accelya-m1-suhita-data-<account-id>/artifacts/app.war --profile accelya
```

## 3. Deploy
```
aws cloudformation deploy --template-file day1\war-deploy\template.yaml --stack-name accelya-m1-suhita-war --capabilities CAPABILITY_NAMED_IAM --region us-east-1 --profile accelya --parameter-overrides LearnerId=suhita WarBucket=accelya-m1-suhita-data-<account-id> WarKey=artifacts/app.war AppVersionLabel=v1 "SolutionStackName=<line from step 1>"
```
Takes ~5-10 minutes.

## 4. Get the URL
```
aws cloudformation describe-stacks --stack-name accelya-m1-suhita-war --profile accelya --region us-east-1 --query "Stacks[0].Outputs" --output table
```

## 5. Deploy a new WAR version
Upload with a **new key** (e.g. `artifacts/app-v2.war`), then rerun step 3 with `WarKey=artifacts/app-v2.war AppVersionLabel=v2`.

## 6. Logs
CloudWatch log groups `/aws/elasticbeanstalk/accelya-m1-suhita-war/...` (catalina, access logs), 7-day retention.

## 7. Delete when done (EC2 costs money while it runs)
```
aws cloudformation delete-stack --stack-name accelya-m1-suhita-war --profile accelya --region us-east-1
```

## Six boundary questions

| Hop | Push/pull | Sync/async | Payload | Role | Failure | Correlation ID |
|---|---|---|---|---|---|---|
| S3 -> Beanstalk | Pull (Beanstalk fetches the version) | Async (deploy job) | WAR file | Service role + instance role `s3:GetObject` on that one key | Deploy fails, environment stays on previous version / stack rolls back | Version label (`AppVersionLabel`) |
| Client -> Tomcat | Push (HTTP request) | Sync | HTTP request/response | None (public HTTP endpoint on port 80) | 5xx to client; health turns red | App must read/mint `X-Correlation-Id` header and log it |
| Tomcat -> CloudWatch Logs | Push (log agent) | Async | Log lines | Instance role, `logs:*Put*` on this env's log groups only | Lines buffered then dropped | Whatever the app writes |

## Review notes (for HITL)
- `AWSElasticBeanstalkEnhancedHealth` (service role) is AWS-managed with `Resource: "*"` - accepted deviation, Beanstalk requires it.
- Endpoint is **HTTP only, publicly reachable**. Before real use: load balancer + HTTPS certificate, or restrict the security group.
- Sandbox may restrict Beanstalk, EC2 instance types or IAM role creation - if the stack fails on IAM, tell the trainer.
