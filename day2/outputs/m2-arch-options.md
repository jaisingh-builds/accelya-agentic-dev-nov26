# M2 - Cancellation refund decision: three architecture options

Prompt: `day2/prompts/m2-arch-variants.md`. Region us-east-1. Load: 4,000 cancellations/day, peaks of 50/min.
Ordering is required per `pnr`. Every option uses the correlation id `correlation_id` and never logs
`passenger_name`, `contact_email` or `fare_amount`.

---

## Option A - SQS FIFO -> Lambda -> DynamoDB  (recommended)

**Summary:** The producer sends each cancellation to an SQS FIFO queue grouped by pnr. One Lambda decides the refund and writes it to a DynamoDB decisions table that the settlement team reads.

**Services in order:** Producer -> SQS FIFO `accelya-m2-<L>-cancellations.fifo` (MessageGroupId = pnr, DLQ) -> Lambda `accelya-m2-<L>-refund-decision` -> DynamoDB `accelya-m2-<L>-refund-decisions`

**Hop 1: Producer -> SQS FIFO**
| # | Answer |
|---|---|
| 1 Push/pull | Push. The producer calls `sqs:SendMessage`. |
| 2 Sync/async | Sync for the producer (it waits for the SendMessage ack, under 100 ms). The producer is async from the decision. |
| 3 Payload | Cancellation event JSON v1 (`event_id`, `pnr`, `ticket_number`, `fare_class`, `departure_status`, `no_show_flag`, `fare_amount`). Accelya owns it: fields can be added, never removed or renamed. `MessageDeduplicationId = event_id`. |
| 4 Role | Producer role: `sqs:SendMessage` on the queue ARN only. |
| 5 Failure | SDK retries on 5xx or throttling. If it still fails, the producer keeps the event and retries. Dedup on `event_id` makes retries safe for 5 minutes. |
| 6 Corr. ID | Message attribute `correlation_id`, minted by the producer if it has none. |

**Hop 2: SQS FIFO -> Lambda**
| # | Answer |
|---|---|
| 1 Push/pull | Pull. The Lambda event source mapping polls the queue. |
| 2 Sync/async | Async for the producer. The poller waits for the Lambda (timeout 30 s, visibility timeout 180 s). |
| 3 Payload | SQS event `Records[]`; AWS versions it. Body = the event v1 above. |
| 4 Role | Lambda role: `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` on the queue ARN. |
| 5 Failure | `ReportBatchItemFailures`. On FIFO, stop at the first failure and return it and every later messageId in that group. After `maxReceiveCount = 3` the message goes to the DLQ `accelya-m2-<L>-cancellations-dlq.fifo`. A malformed body is a batch item failure. |
| 6 Corr. ID | Read from `messageAttributes.correlation_id`, or mint `m2-<uuid>`. Written on every log line together with `message_id`. |

**Hop 3: Lambda -> DynamoDB**
| # | Answer |
|---|---|
| 1 Push/pull | Push. The Lambda calls `dynamodb:PutItem`. |
| 2 Sync/async | Sync; SDK timeout 3 s. |
| 3 Payload | Decision item `{event_id (PK), pnr, ticket_number, decision, refund_rule_id, refund_amount, settlement_date, correlation_id}`. GSI on `settlement_date` so the settlement team can query a day. |
| 4 Role | Lambda role: `dynamodb:PutItem` on the table ARN only. Settlement read role: `dynamodb:Query` on the table and GSI ARNs. |
| 5 Failure | Conditional put (`attribute_not_exists(event_id)`) makes it idempotent. A throttle or 5xx error fails the record, and SQS redelivers it. |
| 6 Corr. ID | Stored as an attribute on the item, so a decision can be traced back to the logs. |

**Risks**
1. One bad message blocks its whole pnr group until it reaches the DLQ. That is correct for ordering, but it delays that passenger's rebooking.
2. FIFO throughput is limited (300 msg/s without batching). That is far above 50/min, but needs high-throughput mode if volume grows a lot.

**Cost driver:** Lambda invocations and DynamoDB writes (~120k/month, both a few dollars). The SQS FIFO request count is close to zero.

---

## Option B - EventBridge -> SQS FIFO -> Lambda -> EventBridge (event-driven fan-out)

**Summary:** Cancellations are published to a custom EventBridge bus. A rule routes them to the FIFO queue for the decision Lambda. The Lambda publishes `refund.decided` back to the bus, so settlement and other consumers subscribe without the Lambda knowing about them.

**Services in order:** Producer -> EventBridge bus `accelya-m2-<L>-bus` -> rule -> SQS FIFO (MessageGroupId = `$.detail.pnr`, DLQ) -> Lambda -> EventBridge `refund.decided` -> rule -> SQS `accelya-m2-<L>-settlement` (settlement reads it)

**Hop 1: Producer -> EventBridge**
| # | Answer |
|---|---|
| 1 | Push. `events:PutEvents`. |
| 2 | Sync for the ack, async after that. |
| 3 | EventBridge envelope (`source = accelya.cancellation`, `detail-type = cancellation.v1`). `detail` = event v1. |
| 4 | Producer role: `events:PutEvents` on the bus ARN. |
| 5 | Check `FailedEntryCount` and retry the failed entries. Archive on the bus for replay. |
| 6 | `detail.correlation_id`. |

**Hop 2: EventBridge -> SQS FIFO**
| # | Answer |
|---|---|
| 1 | Push. The rule target delivers to the queue. |
| 2 | Async. |
| 3 | The rule's input path passes `detail` as the body; MessageGroupId = `$.detail.pnr`. |
| 4 | Queue resource policy allows `sqs:SendMessage` from the rule ARN only. |
| 5 | EventBridge retries for up to 24 h, then sends to the rule's target DLQ (a standard SQS queue). |
| 6 | Stays inside the body as `correlation_id`. |

**Hop 3: SQS FIFO -> Lambda** - same as Option A, Hop 2.

**Hop 4: Lambda -> EventBridge (`refund.decided`)**
| # | Answer |
|---|---|
| 1 | Push. `events:PutEvents`. |
| 2 | Sync; 3 s timeout. |
| 3 | `detail-type = refund.decided.v1`, detail = `{event_id, pnr, decision, refund_rule_id, refund_amount, correlation_id}`. |
| 4 | Lambda role: `events:PutEvents` on the bus ARN. |
| 5 | A failed entry fails the record, and SQS redelivers it. Consumers must dedupe on `event_id`. |
| 6 | `detail.correlation_id`. |

**Hop 5: EventBridge -> settlement SQS** - push, async, resource policy for the rule ARN, rule DLQ, and `correlation_id` in the body.

**Risks**
1. More hops: a lost or misrouted event is harder to trace, and needs correlation ids plus an archive to debug.
2. No single store of all decisions: the settlement team must keep its own copy, or a second rule must write to S3 or DynamoDB.

**Cost driver:** EventBridge events (~240k/month at $1 per million, so cents). The extra SQS queue and the Lambda are the rest. Cost is low, and the main cost is operational complexity.

---

## Option C - DynamoDB Streams (table-first)

**Summary:** The producer writes each cancellation into a DynamoDB table keyed by pnr. DynamoDB Streams, which keeps order per item key, triggers the decision Lambda, and the Lambda writes the decision back to the same item.

**Services in order:** Producer -> DynamoDB `accelya-m2-<L>-cancellations` (PK = pnr, SK = event_id) -> DynamoDB Stream -> Lambda -> same table (decision attributes)

**Hop 1: Producer -> DynamoDB**
| # | Answer |
|---|---|
| 1 | Push. `dynamodb:PutItem`. |
| 2 | Sync; 3 s timeout. |
| 3 | Item = event v1 + `status = RECEIVED`. Accelya owns the schema. |
| 4 | Producer role: `dynamodb:PutItem` on the table ARN. |
| 5 | SDK retries. The conditional put on `event_id` makes it idempotent. |
| 6 | `correlation_id` attribute on the item. |

**Hop 2: DynamoDB Stream -> Lambda**
| # | Answer |
|---|---|
| 1 | Pull. The event source mapping polls stream shards. |
| 2 | Async for the producer. |
| 3 | Stream record with `NewImage` (DynamoDB JSON); AWS versions it. Filter on `eventName = INSERT` so the Lambda's own update does not re-trigger it. |
| 4 | Lambda role: `dynamodb:GetRecords`, `GetShardIterator`, `DescribeStream`, `ListStreams` on the stream ARN. |
| 5 | Bisect on error, `MaximumRetryAttempts = 3`, on-failure destination SQS `accelya-m2-<L>-decision-dlq`. Records expire from the stream after 24 h. |
| 6 | Read from `NewImage.correlation_id`. |

**Hop 3: Lambda -> DynamoDB (update)**
| # | Answer |
|---|---|
| 1 | Push. `dynamodb:UpdateItem`. |
| 2 | Sync. |
| 3 | Sets `decision`, `refund_rule_id`, `refund_amount`, `status = DECIDED`, `decided_at`. |
| 4 | Lambda role: `dynamodb:UpdateItem` on the table ARN. |
| 5 | Conditional on `status = RECEIVED`, so it is idempotent. On failure the shard retries. |
| 6 | The item already carries `correlation_id`. |

**Risks**
1. One failing record blocks its whole stream shard (all pnrs on it), not just one pnr. A poison record can stall many passengers until its retries run out.
2. The table becomes both the inbox and the record of decisions, so a schema change touches producers and the settlement team at the same time.

**Cost driver:** DynamoDB write units (two writes per cancellation, ~240k/month on on-demand). Stream reads by Lambda are free.

---

## Comparison

| | A: SQS FIFO -> Lambda -> DynamoDB | B: EventBridge fan-out | C: DynamoDB Streams |
|---|---|---|---|
| Per-pnr ordering | Yes (MessageGroupId) | Yes (FIFO behind the rule) | Yes (per item key) |
| Blast radius of a bad record | One pnr group | One pnr group | Whole shard |
| Dead-letter handling | SQS DLQ, simple redrive | Rule DLQ + SQS DLQ | On-failure destination, 24 h stream limit |
| Settlement team sees every decision | Query the DynamoDB GSI | Subscribe via its own rule | Query the table |
| Hops / moving parts | 3 / low | 5 / high | 3 / medium |
| Fits the Day 2 handler spec (SQS records) | Yes | Yes | No (stream records) |
| Monthly cost at 4k/day | Low (a few $) | Low (a few $) | Low (a few $) |
| **Verdict** | **Recommended** | When more teams need the decisions | Only if the event store must also be the system of record |

**Recommendation: Option A.** It meets the per-pnr ordering need with the fewest moving parts, keeps a bad record from affecting other pnrs, and matches the SQS handler you build in Lab 3.

## Estimated monthly cost (us-east-1, list price, free tier ignored)

**Assumptions:**
- 4,000 cancellations/day x 30 = **120,000 events/month**.
- Lambda: 256 MB, ~200 ms per event, 1 invocation per event (worst case; the 50/min peak gives small batches).
- Items and messages under 1 KB.
- ~1.3 KB of logs per event (3 JSON lines plus Lambda START/END/REPORT), 7-day retention.

**Unit prices used:**

| Service | Price |
|---|---|
| Lambda | $0.20 per 1M requests + $0.0000166667 per GB-s |
| SQS | FIFO $0.50 per 1M requests; standard $0.40 per 1M |
| DynamoDB on-demand | $0.625 per 1M write units, $0.125 per 1M read units; storage $0.25 per GB-month |
| EventBridge custom events | $1.00 per 1M |
| CloudWatch Logs ingestion | $0.50 per GB |

Check these against the AWS Pricing Calculator before quoting them.

| Line item | A: SQS FIFO + DynamoDB | B: EventBridge fan-out | C: DynamoDB Streams |
|---|---|---|---|
| Lambda (120k req + 6,000 GB-s) | $0.12 | $0.14 (extra PutEvents call) | $0.12 |
| SQS | $0.50 (~1M req: send, receive, delete + ~650k empty long polls) | $0.66 (FIFO $0.50 + settlement queue ~400k req) | ~$0 (DLQ idle) |
| DynamoDB writes | $0.15 (240k WRU: item + GSI) | - | $0.23 (360k WRU: insert, update, GSI) |
| DynamoDB storage + reads | $0.02 (60 MB/month, growing ~$0.02/month) | - | $0.03 |
| EventBridge | - | $0.25 (240k events + archive) | - |
| CloudWatch Logs | $0.08 (156 MB) | $0.09 | $0.08 |
| **Total / month** | **~$0.90** | **~$1.15** (~$1.35 with a decision store) | **~$0.45** |
| At 10x volume (40k/day) | ~$6 | ~$9 | ~$4.5 |

**Why each total comes out as it does:**
- **A:** the largest item is SQS. The Lambda poller long-polls the queue all the time, so ~650k empty receives cost money even when there is no traffic. That part is fixed, so A's cost grows less than 10x at 10x volume.
- **B:** you pay twice for each event (cancellation in, `refund.decided` out) on EventBridge, plus a second queue for the settlement team. It also has no store of decisions; adding one costs the same as A's DynamoDB line.
- **C:** cheapest, because Lambda reads DynamoDB Streams for free and there is no idle queue polling. It writes 3 units per event instead of 2, but that costs less than A's SQS line.
- **Not included:**
  - Free tier, which would cover almost all of this in a sandbox.
  - A customer-managed KMS key, which adds $1/month per key plus $0.03 per 10k requests. Use SSE-SQS and AWS-owned DynamoDB keys to avoid it.
  - Data transfer, which is zero inside the region.

**Takeaway:** all three cost about $1/month or less, so the AWS bill should not decide the choice. Decide on how far a bad record spreads, the number of hops to run, and how well the option fits the Lab 3 handler. That still points to **Option A**: it costs ~$0.45/month more than C, but a bad record blocks only one pnr instead of a whole stream shard.

Notes for the reviewer:
- The Lab 3 handler docstring says "STANDARD SQS queue". Per-pnr ordering needs FIFO, so the handler must use the FIFO rule: stop at the first failure and return that messageId and every later one.
- The prompt lists `PENDING_REVIEW` as a decision, but the handler spec and `refund_rules.json` only have APPROVE / REJECT / MANUAL_REVIEW. Agree on one set before building.
