# Part B · 5-minute walkthrough

Participant: `darshan` · Run: `darshan-d10-001` · Branch: `day10-darshan`

My evidence note is `day10/design/m10-trace-darshan.md`. All the command outputs are saved in
`day10/capstone/artifacts/darshan-d10-001/`, so anyone can check them after my sandbox is gone
(`MANIFEST.json` says ALL OK).

## What I will show, minute by minute

| Minute | Topic | What I say and show |
|---|---|---|
| 0-1 | The estate and the scope | Four stacks: **m4** takes the ticket-issue CSV from S3 raw/, validates it and writes a manifest. **m5** is a Fargate job that turns validated files into curated Parquet. **m8** takes cancellations through API Gateway into an SQS FIFO queue, the decider Lambda decides the refund (and asks the SageMaker model `refund-risk-v1` when it's an APPROVE), then stores it in DynamoDB and Firehose. **m10** is Glue + Athena for the queries. Two things are not real yet and I say so: the booking is **seeded** from `bookings.json`, and settlement is **projected** (fare minus approved refund, no remittance matching). On screen: `env.sh` output and `alarms.py` (3 alarms, none firing) |
| 1-2 | One ticket from issue to settlement | I traced the whole run with one prefix: `insights.py trace --run darshan-d10-001` gives 52 lines across the three log groups. m4 received and validated the file at 11:02:16, m5 finished at 11:02:50, m8 decided at 11:03:36. The ticket I follow is **KT9YF9**: it's high value, so it went to MANUAL_REVIEW (R-HIGHVALUE) and the model was never called. In the settlement query its full fare of 77329.50 is still there and the refund is shown as **open**, not deducted |
| 2-3 | Every event accounted for | My reconcile query matches events by **event_id**, not by count: 6 out of 6 are OK, nothing missing, extra or doubled. The queue and the DLQs are empty. The over-refund check returns 0 rows. Totals: 140328.23 issued − 59801.61 refunded = **80526.62** net, with 1 ticket waiting for review |
| 3-4 | Replay and determinism | I replayed all 6 events from the S3 archive with new dedup IDs. The decider said `refund.duplicate_skipped` for all 6. I took a sha256 of the idempotency table, the ticket table and the decisions folder before and after: identical, so **nothing changed**. After the replay the reconcile query shows each event received twice but still decided once. The local determinism test is 3/3 |
| 4-5 | What I'd change, and the AI output I trusted least | **Change:** the Lambdas still use the AWS-managed `AWSLambdaBasicExecutionRole`, which allows `logs:*` on every resource. I'd replace it with a policy limited to each function's own log group. **Trusted least:** a CloudWatch filter the assistant wrote to count decisions. It returned 0 of 6 and no error, so it looked like nothing had happened. I only found out because I checked a second way and saw all 6. Since then I don't trust a query that can come back empty unless I also check something I know is there |

## Questions I expect, and my answers

| Question | My answer |
|---|---|
| What makes the replay safe? | The idempotency check in the decider (step 5b). It looks up the event_id, finds the decision already stored and emitted with the same payload hash, and skips. It's not the FIFO dedup that protects us: I gave the replay new dedup IDs on purpose, and it was still skipped |
| What happens to a MANUAL_REVIEW refund? | It's stored and a notification goes to the review inbox (PNR masked). The money is **not** deducted: the settlement query shows it as an open refund, and the open-reviews query lists it. A reviewer closes it by sending a `refund_correction` event, nobody edits the data directly |
| Where is the money a decimal? | Everywhere. The fare arrives as a string like "8450.00", `decide()` uses Python `Decimal` with ROUND_HALF_UP (75 % of 8289.50 = 6217.13), the decision record keeps it as a string, the Parquet column is `decimal(12,2)`, and every query casts to `DECIMAL(12,2)`. That's why the totals match to the cent |
| Who can send to the queue? | API Gateway, after it checks the API key and validates the body against the schema. For a replay, an operator with `sqs:SendMessage`. In production the queue policy should allow only the API role and a replay role; in my sandbox I replayed with my own credentials |
| What is the 3 a.m. alarm? | `dlq-not-empty`: a message has failed 5 times and is in the DLQ. I'd read its trail in the logs by correlation_id, fix the cause, deploy the fix, and only then redrive the message |

---

## 03 · Defend it: how I score myself on the 12-row checklist

I used the same rule as the reviewers: 0 = missing, 1 = partly or only claimed, 2 = shown with evidence. I only gave
myself a 2 where a reviewer can open a file and see it. The `NN_*.txt` files are in
`day10/capstone/artifacts/darshan-d10-001/`.

| # | Area | My score | Where to check | My reasoning |
|---|---|---|---|---|
| 1 | Correctness and scope | **2** | `15_golden_day8.txt` (decide 24/24, risk 23/23, decider 35/35), `14_determinism.txt` (3/3), `01_env.txt` | All tests pass, and I state clearly what is seeded and what is projected (trace note, minute 0-1, backlog items 1 and 2) |
| 2 | Idempotency | **2** | `06_trace_replay_111637.txt`, `darshan-d10-001-replay-111637.json`, `replay.py` | I waited until all 6 replayed events had an outcome before checking. I compared hashes, not counts, so even a small change inside an item would have shown up |
| 3 | Ordering | **2** | `day10/capstone/artifacts/darshan-d10-uh1/``unhappy_check.txt`; `replay.py` (`MessageGroupId = PNR`); the stale cases in the 24 golden tests | Shown live (2026-12-09, Day 9 estate, same decider code): cancellation B for the same ticket with an earlier timestamp than A came out **REJECT R-STALE**, and the ticket item's sha256 was identical before and after B. The FIFO group is the PNR |
| 4 | Money | **2** | `08_q12_over_refund.txt`, `09_q13_settlement.txt`, `10_q14_settlement_totals.txt`, `sql/13_settlement.sql` | Decimal everywhere, 0 over-refunds, totals match to the cent, only APPROVE is deducted and the review stays open |
| 5 | Reconciliation | **2** | `07_q11_reconcile.txt`, `sql/11_reconcile.sql`, `12_queues_dlq.txt` | Matched by event_id with a full outer join, so an extra decision would show up too. I count distinct outcomes, so a duplicate Firehose delivery isn't reported as a double decision |
| 6 | Traceability | **2** | `03_trace_run.txt` (64 lines: the run plus its replay), `04_trace_pnr_KT9YF9.txt`, `05_trace_pnr_6MBA97.txt` | One prefix finds all three services. For an approved ticket you can see the model call; for the review ticket you can see why there isn't one |
| 7 | Failure paths | **2** | `day10/capstone/artifacts/darshan-d10-uh1/``unhappy_check.txt`, `alarm_history.txt`, `queues.txt`; `day9/reviews/m9-incident-darshan.md` (branch `day9-darshan`) | Poison event (ticket not in the booking reference): BookingNotFound on attempts 1-5, `event.retrying` × 4 then `event.dead_lettering`, events DLQ = 1. `oldest-message-age` fired at +6 min 50 s and `dlq-not-empty` at +17 min 12 s. A cold model call fell back to **MANUAL_REVIEW R-NOMODEL** (story A). DLQ disposition written: don't redrive a missing booking; a person checks it first |
| 8 | Observability | **2** | `day9/design/m9-lab1-darshan.md` and `day9/template.yaml` on branch `day9-darshan`; `02_alarms.txt` | Day 9 is now pushed: 7 alarm thresholds each with the fact behind it, dashboard 6/6 + 4 alarms 4/4 (deployed, 7 alarms, 0 in ALARM after traffic), every alarm description starts "Runbook -" |
| 9 | Security | **1** | `16_decider_logs_contract.txt` (logs CONFORMANT); `day9/reviews/m9-iam-review-darshan.md` (branch `day9-darshan`) | No personal data in logs or decisions, and the **processor's** managed `AWSLambdaBasicExecutionRole` is replaced by `CreateLogStream` + `PutLogEvents` on its own log group (deployed, proven with a new log stream). Still a 1: the decider and the ECS task still use managed policies; each has a written fix in the IAM review (backlog #3) |
| 10 | Cost | **2** | `day10/capstone/artifacts/darshan-d10-uh1/``cleanup_day9.txt`; `day9/reviews/m9-cost-review-darshan.md` (branch `day9-darshan`) | Both WATCH lines decided (SageMaker log group retention, m4 bucket lifecycle) with prices read on 2026-12-09 or measured values; cleanup output saved: every stack deleted, the left-overs check printed nothing |
| 11 | HITL | **2** | `13_review_inbox.txt`, `11_q15_open_reviews.txt` | The review inbox only receives MANUAL_REVIEW decisions, and the metrics show one message arrived at 10:59 UTC. The open-reviews query lists it with its correlation_id |
| 12 | AI use | **2** | The AI-use log below, and `day7/design/m7-lab1-darshan.md` on branch `day7-darshan` | I worked with an assistant (Devin) on the course prompts. Below are the outputs I didn't accept and why |

**My total: 23 / 24** (eleven 2s, one 1; it was 19 / 24 before the Day 9 work and the unhappy-path run on 2026-12-09). I'd call it *ready after fixes*: the one 1 is row 9, the managed policies still on the decider and the ECS task.

### AI-use log: what the assistant got wrong and how I caught it

| # | What the assistant produced | What was wrong | How I caught it | What I used instead |
|---|---|---|---|---|
| 1 | A CloudWatch filter `{ $.correlation_id = "darshan-d10-001-*" }` to count decisions | Returned 0 of 6 without any error | Checked a second way (plain-text filter, all pages) and found all 6 | The second check. Lesson: an empty result needs a positive control |
| 2 | Day 6: a lambda passed as the Powertools record handler | Powertools calls it as `record_handler(record=...)`, so every record failed (5/14 tests) | The tests | A named function `_record_handler(record)`: 14/14 |
| 3 | The first version of `collect_artifacts.py` called `bash` | On Windows that started WSL's bash, which printed garbage but still exited 0 | I read the output file instead of trusting the exit code | Git Bash by full path, and any error output from a bash step now counts as a failure |
| 4 | Using `inbox.py` as an evidence step | It deletes the messages it prints, so collecting the evidence used it up | The second collection showed 0 messages | Proof that doesn't delete anything: the subscription filter plus SNS / SQS metrics |
| 5 | The Day 7 Orchestrator sketch | The DynamoDB error name in its retry rule wasn't checked, and it gave no cost figure for the other option | My own review against the AWS docs | Written up in `day7/design/m7-lab1-darshan.md` (branch `day7-darshan`); the three AWS facts I checked were correct |
