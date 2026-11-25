# M1 architecture options - vishal

_model: us.anthropic.claude-sonnet-4-5-20250929-v1:0 | tokens in/out: 757/2000_

## Prompt

## Business requirement (one line, from the business)
Every time an agency uploads a daily ticket-issue file, finance must see how many tickets arrived, per airline, within 5 minutes.

## Technical prompt

**Role:** You are designing for Accelya's settlement platform on AWS (region us-east-1).

**Input:** CSV file `ticket_issue_<airline>_<date>.csv`, ~20 MB (about 150,000 rows; up to 50 MB on peak days), UTF-8 with a header row, columns: pnr, ticket_number, airline_code, fare_class, od_pair, issue_date, fare_amount, currency, agency_iata.

**Arrival:** Batch window 00:00-03:00 UTC every day. One file per airline per day (3 airlines today: AI, BA, EK; plan for up to 20), uploaded by agencies to the landing bucket. Several files can land at the same moment. Late or re-sent files may arrive after 03:00, and the same file can be uploaded twice (agency retry, manual re-send, or a corrected file with the same name).

**Must:**
- Count each file exactly once. Finance must never see duplicated counts. Treat a re-upload with identical content (same airline_code + date + content hash/ETag) as a duplicate: log it as `file.duplicate`, quarantine it, and do not count it again. Treat a file with the same name but different content as a correction: keep both versions and flag it for manual review instead of silently overwriting.
- Make row counts per airline_code visible within 5 minutes of upload, with a correlation_id that links the upload, the count and the move.
- Keep the original file unchanged for audit (byte-for-byte copy under `raw/`, never edited in place), and keep processing safe to retry, so a Lambda retry of the same event never double-counts.

**Must not:**
- No servers or containers to patch; no always-on compute between 03:00 and 00:00.
- Never log file contents, fare_amount values, or lists of pnr/ticket_number. Log identifiers and counts only.

**Constraints:** serverless only; sandbox limits: max 10 Lambda functions, Lambda memory max 2048 MB, no public buckets, IAM with named actions on ARN-scoped resources only (no `*`).

**Output wanted:** two architecture options, answered against the six service-boundary questions for every hop. For each option, also say how it detects and handles duplicate files, and whether a 20 MB file fits in Lambda memory and its 15-minute timeout or has to be streamed.


## Bedrock answer

# Option 1: S3 → Lambda → DynamoDB → EventBridge → Lambda → QuickSight

**Summary:** Event-driven pipeline with DynamoDB deduplication table and EventBridge for finance notification.

## AWS Services in Order
1. S3 (landing bucket)
2. Lambda (validator & counter)
3. DynamoDB (deduplication + counts table)
4. S3 (raw bucket for audit)
5. S3 (quarantine bucket for duplicates)
6. EventBridge (custom event bus)
7. Lambda (finance aggregator)
8. DynamoDB (finance dashboard table)
9. QuickSight (finance view)

## Service Boundary Analysis

### Hop 1: S3 landing → Lambda validator

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (S3 Event Notification) |
| **Sync or Async** | Async |
| **Payload shape** | S3 event JSON with bucket/key/ETag/size; Lambda reads file from S3 |
| **IAM role** | Lambda execution role with `s3:GetObject` on `arn:aws:s3:::landing-bucket/ticket_issue_*` |
| **Failure path** | Lambda DLQ → SQS; S3 event retries 3x; CloudWatch alarm on DLQ depth |
| **correlation_id** | Generated in Lambda from `${airline_code}_${date}_${ETag.substring(0,8)}`; stored in DynamoDB and tagged on S3 copy |

### Hop 2: Lambda validator → DynamoDB deduplication

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (SDK call) |
| **Sync or Async** | Sync (conditional PutItem with attribute_not_exists) |
| **Payload shape** | Item: `{pk: "FILE#${airline}#${date}", sk: "${ETag}", correlation_id, upload_ts, status, row_count}` |
| **IAM role** | Lambda execution role with `dynamodb:PutItem`, `dynamodb:GetItem` on `arn:aws:dynamodb:us-east-1:*:table/FileRegistry` |
| **Failure path** | ConditionalCheckFailedException = duplicate detected; Lambda logs `file.duplicate`, writes to quarantine bucket, returns success without counting |
| **correlation_id** | Written as attribute in DynamoDB item |

### Hop 3: Lambda validator → S3 raw bucket

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (CopyObject) |
| **Sync or Async** | Sync |
| **Payload shape** | S3 CopyObject API with source bucket/key; destination `raw/${airline_code}/${date}/${correlation_id}.csv`; object tagging with correlation_id |
| **IAM role** | Lambda execution role with `s3:GetObject` on landing, `s3:PutObject`, `s3:PutObjectTagging` on `arn:aws:s3:::raw-bucket/raw/*` |
| **Failure path** | Lambda retries CopyObject 3x with exponential backoff; on final failure writes to DLQ and marks DynamoDB status=FAILED |
| **correlation_id** | S3 object tag `CorrelationId=${correlation_id}` |

### Hop 4: Lambda validator → EventBridge

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (PutEvents) |
| **Sync or Async** | Async |
| **Payload shape** | Custom event: `{source: "settlement.upload", detail-type: "FileProcessed", detail: {correlation_id, airline_code, date, row_count, upload_ts}}` |
| **IAM role** | Lambda execution role with `events:PutEvents` on `arn:aws:events:us-east-1:*:event-bus/settlement-bus` |
| **Failure path** | EventBridge returns success/failure synchronously; Lambda logs failure and writes to DLQ; EventBridge has archive/replay for recovery |
| **correlation_id** | In event detail payload |

### Hop 5: EventBridge → Lambda finance aggregator

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (EventBridge rule target) |
| **Sync or Async** | Async |
| **Payload shape** | Same event JSON from EventBridge |
| **IAM role** | EventBridge service role with `lambda:InvokeFunction` on `arn:aws:lambda:us-east-1:*:function:FinanceAggregator`; Lambda execution role for DynamoDB writes |
| **Failure path** | Lambda retries 2x; DLQ for final failures; EventBridge rule has DLQ target |
| **correlation_id** | Passed through in event detail |

### Hop 6: Lambda finance aggregator → DynamoDB finance table

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Push (UpdateItem with ADD) |
| **Sync or Async** | Sync |
| **Payload shape** | Item: `{pk: "DAILY#${date}", sk: "AIRLINE#${airline_code}", row_count (number), last_update_ts, correlation_ids (string set)}` |
| **IAM role** | Lambda execution role with `dynamodb:UpdateItem` on `arn:aws:dynamodb:us-east-1:*:table/FinanceDashboard` |
| **Failure path** | DynamoDB client retries with exponential backoff; Lambda DLQ on final failure; idempotent ADD operation safe for retries |
| **correlation_id** | Added to string set attribute `correlation_ids` for audit trail |

### Hop 7: DynamoDB finance table → QuickSight

| Aspect | Answer |
|--------|--------|
| **Push or Pull** | Pull (QuickSight SPICE refresh every 5 min) |
| **Sync or Async** | Sync query |
| **Payload shape** | DynamoDB Scan/Query via Athena Federated Query or direct DynamoDB connector; returns `{date, airline_code, row_count, last_update_ts}` |
| **IAM role** | QuickSight service role with `dynamodb:Scan`, `dynamodb:Query` on finance table ARN |
| **Failure path** | QuickSight shows stale data on query failure; CloudWatch alarm on failed refreshes |
| **correlation_id** | Not exposed in QuickSight; available in DynamoDB for drill-down |

## Duplicate Detection & Handling

**Detection:** Lambda computes SHA-256 hash of file content and compares with S3 ETag (for non-multipart uploads, ETag = MD5). DynamoDB conditional write on `{airline_code, date, ETag}` composite key detects exact duplicates. For same-name different-content: query DynamoDB for existing file with same airline/date but different ETag; if found, copy both to quarantine with suffix `_v1`, `_v2` and publish `FileConflict` event for manual review.

**Memory & Timeout:** 20 MB file easily fits in 2048 MB Lambda memory (10% utilization). Streaming with `readline` or `csv` module processes line-by-line, keeping memory under 100 MB. CSV parsing + counting completes in ~30 seconds, well within 15-minute timeout. 50 MB peak files still fit comfortably.

## Risks

1. **DynamoDB hot partition:** All files for one airline/date write to same partition key. Mitigation: use `FILE#{airline}#{date}#{upload_hour}` to distribute writes, or provision on-demand capacity.
2. **EventBridge event loss:** Rare but possible if Lambda fails to publish and DLQ is misconfigured. Mitigation: write count to DynamoDB *before* EventBridge publish; reconciliation job queries DynamoDB for missing EventBridge events.

---

# Option 2: S3 → SQS → Lambda → Step Functions → Athena/Glue → QuickSight

**Summary:**
