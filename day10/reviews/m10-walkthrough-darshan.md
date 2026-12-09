# Part B · 5-minute walkthrough (one per participant)

Participant: `darshan`  ·  Run shown: `darshan-d10-001`  ·  Branch: `day10-darshan` (`b8b4f36`)  ·  Evidence file:
`day10/design/m10-trace-darshan.md`

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | `source day10/scripts/env.sh darshan`: m4 batch processor (S3 raw/ → Lambda → validated/ + manifest), m5 enrich (Fargate task → curated Parquet), m8 events + model (API → SQS FIFO → decider Lambda → SageMaker `refund-risk-v1` → DynamoDB + Firehose), m10 Glue + Athena. **Seeded:** bookings come from `day8/src/decider/ref/bookings.json` (no booking events). **Projected:** settlement = fare issued − approved refund, before any remittance is matched. `alarms.py`: 3 alarms, 0 in ALARM (`dlq-not-empty`, `oldest-message-age`, `queue-depth`) |
| 1-2 | One ticket, issue to projected settlement | `insights.py trace 30 --run darshan-d10-001`: 52 rows across 3 log groups, in order m4 `file.received` → `zone.written` (11:02:16, `-batch`) → m5 `job.finished` (11:02:50, `-job`) → m8 `refund.decided` (11:03:36). PNR **KT9YF9** (`--run darshan-d10-001-KT9YF9`): `batch.archived` + `refund.decided` = MANUAL_REVIEW **R-HIGHVALUE**, not scored. `13_settlement`: fare 77329.50, approved 0.00, **open 77329.50**, projected_net 77329.50, AWAITING_REVIEW |
| 2-3 | Every event ID accounted for | `11_reconcile`: **6/6 OK** by event_id (archive ⋈ decisions), 0 MISSING / EXTRA / OVERLAP; `queues.sh`: queue + DLQs 0/0 · `12_over_refund`: **0 rows** · `14_settlement_totals`: gross 140328.23 − refunds 59801.61 = **net 80526.62**, 1 awaiting review |
| 3-4 | Two claims: idempotent replay and determinism | `replay.py --run darshan-d10-001`: 6 replayed from `archive/` (new dedup id, cid `…-rpl-111637-<PNR>`), **6/6 `refund.duplicate_skipped`**, idempotency 6 / tickets 6 / decisions 1 — sha256 identical before and after → **UNCHANGED**; `11_reconcile` after: received 2, still 1 decision each · `day10/tests/run_tests.py`: **determinism 3/3** |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | **Change:** the decider and processor still use the AWS-managed `AWSLambdaBasicExecutionRole` (`day4/template.yaml:59`: `logs:*` on `Resource: "*"`) — replace with a policy scoped to the function's own log group (backlog #3). **Trusted least:** the AI-written CloudWatch filter `{ $.correlation_id = "darshan-d10-001-*" }` — it returned **0 of 6** decisions with no error; only a second, independent check (a plain-text filter + paginating `filter_log_events`) showed all 6 were there. A query that silently returns nothing looks exactly like "nothing happened" |

**Questions you should expect from the reviewers:** which step makes the replay safe; what happens to a refund in
MANUAL_REVIEW; where the money is DECIMAL; who can send to the queue; what the 3 a.m. alarm is.

| Question | My answer (with where it's shown) |
|---|---|
| Which step makes the replay safe? | **5b idempotency**: `GetItem(event_id, ConsistentRead)` finds the stored decision, emitted, same `payload_sha256` → `refund.duplicate_skipped`, nothing written (replay outcomes + identical fingerprints). The FIFO dedup id is NOT what protects us: the replay used a NEW one on purpose |
| What happens to a refund in MANUAL_REVIEW? | Stored, notified (review inbox, masked PNR), **not deducted**: `13_settlement` shows it as `open_refund`, `15_open_reviews` lists it. A reviewer closes it with a `refund_correction` event (H1, R-REVIEWED), never by editing data |
| Where is the money DECIMAL? | Event `fare_amount` is a JSON string `^\d{1,9}\.\d{2}$`; `decide()` uses `Decimal` + ROUND_HALF_UP (6G593V: 75 % of 8289.50 = 6217.13); decision records carry strings; curated Parquet `decimal(12,2)`; every SQL casts to `DECIMAL(12,2)`, never double (14: totals reconcile to the cent) |
| Who can send to the queue? | The API Gateway integration role (API key + schema-validated request model) and, for replays, an operator with `sqs:SendMessage`. The reference architecture's queue policy denies everyone else; my replay used my own sandbox credentials (production: the replay task role only) |
| What is the 3 a.m. alarm? | `accelya-m8-darshan-dlq-not-empty` (DLQ depth > 0): a message failed 5 times. Runbook H4: read the dead-letter trail from the logs (`trail.py` / Logs Insights) by correlation_id, fix the root cause, deploy, **then** redrive |
