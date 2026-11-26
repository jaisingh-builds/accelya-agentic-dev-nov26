# M2 proposed solution - SQS -> Lambda -> S3 (learner: psn)

Replaces the three Bedrock options in `day2/outputs/m2-arch-variants-psn.md` after the AGENTS.md review.
Reuses the Day 2 handler (`day2/src/cancellation/handler.py`), which is already SQS-triggered.

## Flow

```
producer -> SQS accelya-m2-psn-cancellations (standard, maxReceiveCount 3)
              +- DLQ accelya-m2-psn-cancellations-dlq  (CloudWatch alarm when depth > 0)
         -> Lambda accelya-m2-psn-refund-decision  (Python 3.12, 256 MB, 30 s timeout, ReportBatchItemFailures)
         -> S3 accelya-m2-psn-decisions/decisions/settlement_date=YYYY-MM-DD/<event_id>.json
              (Block Public Access, SSE-S3, conditional write If-None-Match: *)
```

- Queue visibility timeout 180 s (6x the function timeout).
- 1 Lambda of the 10 allowed. Estimated cost about $0.01/month at 50 cancellations/day.
- Settlement team: read-only access to the `decisions/` prefix. Athena only if they later need queries.

## Decision object (one per event)

`event_id, pnr, ticket_number, airline_code, fare_class, decision, refund_rule_id,
refund_amount (Decimal string, ROUND_HALF_UP, 2 dp), currency, settlement_date, correlation_id, contract_version`

No `passenger_name`, `contact_email` or other passenger fields.

## Six service-boundary questions

Hop SQS -> Lambda: as answered in the `handler.py` docstring.

Hop Lambda -> S3:

| # | Answer |
|---|---|
| 1 Push/pull | Push - Lambda calls `PutObject` |
| 2 Sync/async | Sync; SDK timeout well under the 30 s function timeout |
| 3 Payload | Decision object above, versioned by `contract_version`; additive changes only |
| 4 Role | `s3:PutObject` on `arn:aws:s3:::accelya-m2-psn-decisions/decisions/*`; SQS `ReceiveMessage`, `DeleteMessage`, `GetQueueAttributes` on the queue ARN; logs on its own log group |
| 5 Failure | `412 PreconditionFailed` = already written (duplicate delivery) -> INFO `cancellation.duplicate`, success. Other `ClientError` -> `batchItemFailures` + ERROR with `error_type`/`error_code`. After 3 receives -> DLQ -> alarm |
| 6 Corr. ID | From the SQS message attribute (minted `m2-<hex>` if absent) -> object metadata `x-amz-meta-correlation-id` and the object body |
