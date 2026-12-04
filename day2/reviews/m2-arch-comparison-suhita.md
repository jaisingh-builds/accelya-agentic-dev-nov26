# M2 Lab 1 - comparison of my two architecture options

Source: `day2/outputs/m2-arch-variants-suhita-v2-suhita.md` (Bedrock, Claude Sonnet 4.5, 763 in / 1700 out tokens).
The answer was truncated: Option 1 complete, Option 2 cut off in hop 2, Option 3 and Bedrock's own comparison table missing.
This table is written by the reviewer from the two options that came back.

| | Option 1 | Option 2 |
|---|---|---|
| **Flow** | SQS FIFO → Lambda (decide) → DynamoDB → Streams → EventBridge Pipes → EventBridge → Lambda (settle) → S3 | SQS FIFO → Lambda (decide) → DynamoDB → Streams → Lambda (settle) → S3 |
| **Per-PNR order on arrival** | Yes - one FIFO queue, MessageGroupId = pnr | Yes - same |
| **Order after a failure** | Broken when a message moves to the DLQ (stated) | Same (stated) |
| **Order after DynamoDB** | Lost - stream is ordered per item (event_id), not per PNR | Lost - same |
| **Partial batch failure** | ReportBatchItemFailures: first failure + all later IDs | ReportBatchItemFailures |
| **Decision write safe on retry** | Plain PutItem keyed by event_id (overwrites) | Conditional PutItem `attribute_not_exists(event_id)` - stronger |
| **Settlement written exactly once** | Yes - S3 object key = event_id | Not shown (truncated) |
| **correlation_id** | From SQS messageAttributes, minted if absent, logged | Same |
| **IAM** | Named actions on resource ARNs for queue, table, stream, bus, function, bucket prefix | Named actions on ARNs (hops that came back) |
| **Moving parts** | 6: queue, 2 Lambdas, table, Pipe, event bus (+ 3 DLQs) | 5: queue, 2 Lambdas, table, stream (+ 1 DLQ) |
| **Places a settlement record can be lost** | 2 (Pipe, settlement Lambda) | 1 (settlement Lambda) |
| **Fan-out to other teams** | Easy - add EventBridge rules | Needs a change |
| **Cost** | Low (Lambda, DynamoDB, Pipes, EventBridge events) | Lowest (Lambda, DynamoDB, stream reads) |
| **Flaws found** | "max concurrency 2 per MessageGroupId" is not a real setting | 30-day TTL deletes decisions (bad for audit); flow line says "Decision+Settlement" Lambda and then a second settlement Lambda |

## Decision

**Option 2**, with two fixes: remove the 30-day TTL, and write settlement objects keyed by event_id (as Option 1 does).
It has fewer moving parts, one fewer place to lose a settlement record, and the stronger retry-safe write.
Choose Option 1 instead only if other teams must receive each decision as an event.
