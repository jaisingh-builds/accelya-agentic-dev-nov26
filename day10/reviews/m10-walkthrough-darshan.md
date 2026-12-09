# Part B · 5-minute walkthrough (one per participant)

Participant: `darshan`  ·  Run shown: `darshan-d10-001`  ·  Branch: `day10-darshan`  ·  Evidence file:
`day10/design/m10-trace-darshan.md`  ·  Packaged evidence (scorable after the sandbox is gone):
`day10/capstone/artifacts/darshan-d10-001/` (`MANIFEST.json`: ALL OK)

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

---

## 03 · Defend it: my self-assessment on the 12-row checklist

Scored with the reviewers' own rule (0 missing · 1 partly, or claimed without evidence · 2 shown, with evidence). Every
"2" points at a committed file a reviewer can open; where I only claim something, I score it 1 myself. All `NN_*.txt`
files are in `day10/capstone/artifacts/darshan-d10-001/`.

| # | Area | Self-score | Evidence a reviewer can open | Defence / what I concede |
|---|---|---|---|---|
| 1 | Correctness and scope | **2** | `15_golden_day8.txt` (decide 24/24, risk 23/23, decider 35/35), `14_determinism.txt` (3/3), `01_env.txt` | Seeded booking (`bookings.json`) and projected settlement (fare − approved refund) are said out loud: trace note header, walkthrough minute 0-1, backlog items 1-2. Every claim in my notes matches an artifact |
| 2 | Idempotency | **2** | `06_trace_replay_111637.txt`, `darshan-d10-001-replay-111637.json`, `day10/capstone/replay.py` | All 6 replay outcomes counted (`refund.duplicate_skipped` × 6) BEFORE judging, plus a 70 s Firehose flush. "Unchanged" is a **sha256 over every item / object**, not a count: a flipped `emitted` or bumped `version` would change the hash |
| 3 | Ordering | **1** | `day10/capstone/replay.py` (`MessageGroupId = PNR`); `decide.py` golden cases `stale`, `stale_tie_by_event_id`, `stale_before_state` (inside 24/24) | FIFO group = PNR on the API path and the replay. **Concede:** no R-STALE event was sent in the Day 10 run, so it's shown by tests only, not live. I showed it live on Day 7 (`check_decisions` 13/13 incl. `late → R-STALE`), but those run files are git-ignored |
| 4 | Money | **2** | `08_q12_over_refund.txt` (0 rows), `09_q13_settlement.txt`, `10_q14_settlement_totals.txt`, `sql/13_settlement.sql` | DECIMAL end to end: event fare is a string, `decide()` Decimal + ROUND_HALF_UP (6G593V: 75 % of 8289.50 = 6217.13), SQL `CAST(... AS DECIMAL(12,2))`, totals reconcile to the cent (140328.23 − 59801.61 = 80526.62). Only `decision = 'APPROVE'` is deducted; MANUAL_REVIEW stays open (77329.50) |
| 5 | Reconciliation | **2** | `07_q11_reconcile.txt`, `sql/11_reconcile.sql` | Every event ID OK, matched **by ID** with a FULL OUTER JOIN (so EXTRA is possible), counting distinct outcomes (a Firehose re-delivery is not a false OVERLAP). After the replay: received 2, still 1 decision each. DLQ dispositions in `12_queues_dlq.txt` (all 0) |
| 6 | Traceability | **2** | `03_trace_run.txt` (64 rows: run + replay), `04_trace_pnr_KT9YF9.txt`, `05_trace_pnr_6MBA97.txt` | One prefix `darshan-d10-001` finds m4 (`-batch`), m5 (`-job`) and m8 (`-<PNR>`); a scored PNR shows `inference.scored`, the review PNR shows why it is not scored (R-HIGHVALUE). The thin batch side is discussed in the trace note |
| 7 | Failure paths | **1** | `12_queues_dlq.txt` (every DLQ 0 visible / 0 in flight) | **Concede:** no poison event, no R-NOMODEL in the Day 10 run. Poison → DLQ → trail 7/7 and the DLQ alarm OK → ALARM were shown on Day 7 (`day7/queries/dead_letter_trail.query` on `day7-darshan`), not packaged here |
| 8 | Observability | **1** | `02_alarms.txt` (3 alarms: `dlq-not-empty`, `oldest-message-age`, `queue-depth`, all OK) | **Concede:** my Day 9 branch was not pushed, so no runbook lines or threshold rationale are on GitHub (backlog #4). The 3 a.m. alarm and its runbook are answered in the Q&A below |
| 9 | Security | **1** | `16_decider_logs_contract.txt` (CONFORMANT: no PII in logs), decision record keys in `03_trace_run.txt` / trace note (no names, no emails), masked PNR on the review inbox | No PII in logs or decisions. **Concede:** the estate still uses AWS-managed `AWSLambdaBasicExecutionRole` (`logs:*` on `Resource: "*"`) and `AmazonECSTaskExecutionRolePolicy`: backlog #3, my top fix |
| 10 | Cost | **1** | Lab 5 cleanup: `cleanup_day10.sh darshan` → m10, m4, m5, m8 deleted, the left-overs check printed nothing; m4 log retention 14 days; Athena workgroup 100 MB cut-off (scans ≤ 3.7 KB each in `07`-`11`) | Nothing left running. **Concede:** the Day 9 WATCH lines are not on my branch (backlog #4) |
| 11 | HITL | **2** | `13_review_inbox.txt`, `11_q15_open_reviews.txt` | MANUAL_REVIEW reached the reviewer channel: subscription filter `{"decision":["MANUAL_REVIEW"]}`, 6 published, **1 delivered to the review inbox at 10:59 UTC**, read once by `inbox.py`. q15 lists the open review with its correlation_id |
| 12 | AI use | **2** | The AI-use log below; `day7/design/m7-lab1-darshan.md` on branch `day7-darshan` ("what the assistant got wrong") | Prompts kept (the course prompt files, run through Devin) and the AI outputs I rejected, with why, listed below |

**Self-score: 19 / 24** (eight 2s, four 1s) · **Verdict I'd defend:** ready after fixes. The four 1s are honest gaps,
not hidden ones: two are evidence I produced on earlier days but didn't package (rows 3, 7), two are real fixes in
my backlog (rows 8-10 Day 9, row 9 managed policies).

### AI-use log (row 12): what the assistant produced that I rejected or corrected

| # | AI output | What was wrong | How it was caught | What replaced it |
|---|---|---|---|---|
| 1 | CloudWatch filter `{ $.correlation_id = "darshan-d10-001-*" }` to count decisions | Returned **0 of 6** with no error: a silent false negative | A second, independent check (plain-text filter + paginating `filter_log_events`) found all 6 | The paginated check; the lesson: never trust a query that can return "nothing" without a positive control |
| 2 | Day 6 consumer: a lambda as the Powertools record handler | Powertools calls it as `record_handler(record=...)`: every record failed (5/14 tests) | The test suite | A named `_record_handler(record)`, 14/14 |
| 3 | `collect_artifacts.py` v1 ran `bash` | On Windows that is WSL's bash: the env step "passed" with garbage output (exit 0) | I read the artifact instead of trusting the exit code | Git Bash by full path; any stderr on a bash step counts as FAILED |
| 4 | Evidence step `inbox.py` | It DELETES what it prints, so collecting evidence consumed the evidence | The second collection showed 0 messages | A read-only proof: subscription filter + SNS / SQS CloudWatch metrics |
| 5 | Day 7 Lab 1 sketch of the Orchestrator | Unverified Step Functions error name for the DynamoDB transaction catch; no dollar figure for A | My own review against the docs | Recorded in `day7/design/m7-lab1-darshan.md` (branch `day7-darshan`); three AWS claims checked against the docs and found correct |
