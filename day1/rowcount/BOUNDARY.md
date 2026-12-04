# Row-count Lambda - service boundaries

Stack `accelya-m1-<learner>-rowcount`. Counts data rows in ticket-issue CSV files
dropped into `raw/` of its own bucket and logs the count. Nothing else is written.

## Landing zones

One bucket, `accelya-m1-<learner>-rowcount-<acct>`, split into four prefixes.
Lifecycle rules live in `template.yaml`. `scripts/create_zones.sh` creates the
zero-byte markers so the zones are visible before the first file lands.

| Zone | Holds | Who writes (today) | Lifecycle |
|---|---|---|---|
| `raw/` | Files exactly as landed from the feed | Uploader | Expire after 30 days |
| `validated/` | Files that passed schema and row checks | Nobody yet (future validator) | Expire after 90 days |
| `curated/` | Settlement-ready, deduplicated data | Nobody yet | Kept |
| `quarantine/` | Files that failed checks, held for manual review | Nobody yet | Expire after 14 days |

Bucket-wide: public access blocked, ACLs disabled (`BucketOwnerEnforced`), SSE-S3
encryption, non-TLS requests denied, incomplete multipart uploads aborted after
1 day. The row-count role can only read `raw/*`. It has no access to the other zones.

## Hop 1: S3 -> Lambda

| # | Answer |
|---|---|
| 1 | Push. S3 event notification (`s3:ObjectCreated:*`, prefix `raw/`, suffix `.csv`) invokes the function. |
| 2 | Async. S3 does not wait. Lambda retries a failed async invoke up to 2 more times (`MaximumRetryAttempts: 2`); events older than 1 h are dropped (`MaximumEventAgeInSeconds: 3600`). |
| 3 | S3 event JSON - `Records[].s3.bucket.name`, `Records[].s3.object.key` (URL-encoded), `size`. AWS owns and versions it. |
| 4 | S3 calls `lambda:InvokeFunction` via the resource policy SAM generates, scoped to this bucket and account. |
| 5 | Transient S3 errors re-raise, so the async retries apply. After 2 retries the event is discarded (no DLQ yet - add an on-failure destination before production). Files that can't be parsed (bad encoding, broken CSV) are logged at ERROR with `boundary=s3->lambda` and **not** retried, because retrying gives the same result. |
| 6 | Object metadata `x-amz-meta-correlation-id` if the uploader set it, else minted as `rc-<request-id>-<rand>`. Written on every application log line. |

## Hop 2: Lambda -> S3 (GetObject)

| # | Answer |
|---|---|
| 1 | Pull. The Lambda reads the object. |
| 2 | Sync. Blocked on the botocore call; bounded by the function timeout (60 s). The body is streamed, never fully loaded into memory. |
| 3 | Raw CSV bytes, UTF-8 (BOM tolerated). First row is the header. Object metadata comes back on the same response, so no separate HeadObject call is needed. |
| 4 | `accelya-m1-<learner>-rowcount-role`: `s3:GetObject` on `arn:aws:s3:::accelya-m1-<learner>-rowcount-<acct>/raw/*` only. |
| 5 | `ClientError` is logged at ERROR with `boundary=lambda->s3` and the error code, then re-raised so the async retries apply. |
| 6 | Same correlation id as hop 1. It is read from this response's metadata. |

## Hop 3: Lambda -> CloudWatch Logs

| # | Answer |
|---|---|
| 1 | Push. The runtime ships stdout. |
| 2 | Async from the handler's point of view. |
| 3 | One JSON object per line: `ts`, `level`, `service`, `correlation_id`, `message`, plus identifiers and counts only. Never file contents, PNRs, ticket numbers or fares. |
| 4 | Same role: `logs:CreateLogStream`, `logs:PutLogEvents` on log group `/aws/lambda/accelya-m1-<learner>-rowcount` only. The stack creates the log group itself (7-day retention), so `logs:CreateLogGroup` isn't granted and `AWSLambdaBasicExecutionRole` (`Resource: *`) isn't used. |
| 5 | If logging is denied, the runtime drops the lines. The function still runs. |
| 6 | `correlation_id` field on every line. |
