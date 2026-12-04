# Baggage-delay compensation pipeline (proposal v0.9)

**Goal:** when a checked bag arrives late, pay the passenger an interim compensation automatically.

```mermaid
flowchart LR
  BRS["Baggage system (bag scans)"] -->|"POST /scan"| API["API Gateway"]
  API --> L1["Lambda: ingest"]
  L1 --> Q["SQS standard queue: bag-events"]
  Q --> L2["Lambda: compensate"]
  L2 -->|"read booking"| PSS["Booking API (PSS)"]
  L2 -->|"PutItem"| T[("DynamoDB: payments")]
  L2 -->|"call"| PAY["Payment provider API"]
  L2 --> LOGS["CloudWatch Logs"]
```

## Flow

1. Every bag scan is POSTed to `/scan` (API key auth). The **ingest** Lambda adds `received_at` and forwards to the
   `bag-events` queue. Scans can arrive out of order and the baggage system resends on timeout.
2. **compensate** (batch size 10, timeout 60 s) takes each scan. If the scan status is `DELAYED_24H` it:
   - reads the booking from the PSS API (p99 4 s, no timeout configured),
   - computes compensation = `fare * 0.1` (Python `float`), capped at 100 in the booking currency,
   - writes `{scan_id, pnr, passenger_name, email, amount}` to the `payments` table with `PutItem`,
   - calls the payment provider (`POST /pay`) and logs `print(f"paid {pnr} {passenger_name} {amount}")`.
3. On any exception the whole batch fails and SQS retries it (maxReceiveCount not set, no DLQ).
4. A nightly job lists the payments table and emails finance a CSV.

## Operations

- Logs: retention "never expire". No alarms yet ("we will watch the dashboard").
- IAM: both Lambdas use one role with `AmazonDynamoDBFullAccess` and `AmazonSQSFullAccess`.
- Deployment: console, one account for dev and prod. Rules (the 24 h threshold, 10 %, the cap) are constants in the code.
- Testing: "tested manually with five scans in dev".
- Cost: "Lambda is cheap".
