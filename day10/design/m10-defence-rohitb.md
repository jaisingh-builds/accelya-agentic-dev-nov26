# Day 10 defence pack (rohitb)

This is for the "you defended it" part: five minutes of evidence, a scored review and a backlog to production. Every
claim below points to a file:line, a command or a query, because the checklist scores "they said so" 1 at most. Lines
marked **[run]** were verified in the sandbox run of 13-Dec-2026 (run `rohitb-d10-001`; the lines are in `m10-trace-rohitb.md`); everything else is true offline.

## 1. The 30-second version

We take 6 airline tickets in one CSV file. First the file go to S3, then a Lambda check it, then a container job (Fargate) make it ready for Athena. After that, each ticket get cancelled one by one, and one Lambda decide the refund. It use a small ML model also, to check risk. For every step we use the same run name in the logs, so I can follow one PNR from start to end only in CloudWatch.

Then in Athena I check three things. One, every event id have a decision, nothing is missing. Two, no ticket is refunded more than its fare. Three, how much money is left to settle for each ticket and in total.

After this I send all 6 cancellations again (replay). Nothing changed, no double refund. I proved this by comparing the saved copy of the database rows before and after, not only by counting rows.

Two extra things I did, not asked in the lab:
- I check every decision again by myself from the saved events and the same rules, and all 6 are matching.
- I attack my own system on purpose. I send one changed event with the same id, and one bad event with unknown ticket. The system catch both. The bad one go to the dead letter queue and the alarm start.

What is fake and what is real I say open: the bookings are prepared by us (seeded) and the settlement is only a projection, not real payment. Both are written in the backlog as next work.

## 2. Ten points to defend, each with its evidence

| # | Claim | Evidence | Why not the obvious alternative |
|---|---|---|---|
| 1 | **Money can't be paid twice for one event**, even when we resend on purpose | decider step 5b (`day8/src/decider/handler.py:158-175`) plus a conditional transaction (`store.py`, TransactWriteItems); **verified 13-Dec:** replay 6/6 `refund.duplicate_skipped` | "Exactly-once delivery" doesn't exist on SQS: at-least-once delivery plus an idempotent consumer is the honest design. |
| 2 | **Replay proof is byte-level, not counts** | `replay.py` hashes the raw DynamoDB JSON of every item the replay could touch (the 6 IDEM and 6 TICKETS keys), counts both whole tables (consistent Scan, so a write under any other key shows too), and lists `decisions/` and `firehose-errors/decisions/` (key, ETag, size). Gates G0-G4 refuse to start unless the state is settled. **verified 13-Dec:** verdict `UNCHANGED`, table counts equal | Counts can't see an in-place update: a ticket state change or an `emitted` flip leaves every count equal (`store.py:60-65,78-80`). |
| 3 | **The replay can't be silently dropped** | new `MessageDeduplicationId = rp-<replay_id>-<event_id>`; the body is sent unchanged | Re-POSTing through the API reuses `event_id` as the dedup ID (`day8/template.yaml:427`). Inside 5 minutes SQS drops it while the API still says 200: a false proof. |
| 4 | **A resend never becomes a conflict by accident** | event bodies are frozen in `day10/runs/<run>.json` (one timestamp, taken once); retries send the same bytes (`capstone_flow.post_with_retry`, tested) | A fresh timestamp on resend changes `payload_sha256`, and the decider then records `R-CONFLICT` (`handler.py:161-167`). |
| 5 | **Every event ID is accounted for by ID, and a hidden double decision would show** | `11_reconcile.sql`: expected set = curated tickets ∪ archive originals ∪ scoped decisions. Dedup is on the whole content, so two *different* decisions for one event show as OVERLAP. **verified 13-Dec:** 6/6 OK, `replay_rows` 1 after the replay | Deduping on `decision_id` would merge exactly the defect we look for. A `correlation_id LIKE '<run>%'` match misses never-received events and also catches the replay (`-rp1-`) and drill (`-dr1-`, `-dl1-`) lines. |
| 6 | **DECIMAL end to end** | the CSV keeps the fare as a string; `decide.py` uses `Decimal` with ROUND_HALF_UP; enrich writes `decimal(12,2)`; the SQL uses `CAST(... AS DECIMAL(12,2))`, never DOUBLE or TRY_CAST; totals per currency only. **verified 13-Dec:** `12_over_refund.sql` 0 rows, totals add up, `fare_breaks` 0 | The only float is a model *feature* (`amount_ratio`), never money (`risk.py:51-56`). |
| 7 | **Each decision is right, not only kept** (bonus B5) | `audit.py` re-derives decision, rule and amount from the archived event plus the pinned rules (hash-checked); 4 offline checks catch a changed amount, a pin drift, an unscored APPROVE and a wrong model mapping. **verified 13-Dec:** 6/6 MATCH, before and after the drills | Determinism on the golden set (3/3) is local. This carries it to the real cloud records: an independent second computation of the money. |
| 8 | **The safety nets are tested by attacking them** (bonus B6) | `drill.py --conflict`: R-CONFLICT at 19:17:02, `29GCSP` still `APPROVE R-SAVER` 2,496.74, conflicts 1 in 11, 0 rows in 12, one `H3_CONFLICT` in 15, notice in the review inbox. `drill.py --poison`: `event.retrying` x4 (19:16:58 to 19:25:58, every 3 min), `event.dead_lettering` 19:28:58, DLQ 1, `dlq-not-empty` ALARM 19:34:48 and `oldest-message-age` ALARM 19:24:50 then OK, 6 alarm messages in the ops inbox. **verified 13-Dec** | A detector that has never fired is unproven. |
| 9 | **Cold model can't silently cost a refund** | warm gate: round 2 must be all successes under 2000 ms, else exit 14 before any POST. `invoke_model.py --warm` returns 0 even when every call fails (`invoke_model.py:45-51`), so its exit code is not trusted | A decision is final per event_id: a cold `R-NOMODEL` can't be redone without a new run. 9-Dec evidence: a cold wave gave 8/8 `R-NOMODEL`. |
| 10 | **Zero new infrastructure** | 2 Lambdas of 10; no stack, role or template changed; laptop scripts only. The production homes (Fargate replay, EventBridge copier, views) are in the backlog, each with its reason (plan §4) | Step Functions, Kinesis, Aurora and SQS Standard are named non-goals of the reference architecture (§10). |

## 3. Questions to expect, with answers

The first five are printed in the walkthrough template; the rest are the ones a trainer asks next.

| Question | Answer (and where it shows) |
|---|---|
| Which step makes the replay safe? | Decider step 5b: same event_id and same payload hash with `emitted=true` is a read plus a log line, nothing written (`handler.py:168-171`). The conditional transaction makes "decided once" atomic. My replay adds the gates, so we never replay into a state that is still moving. |
| What happens to a refund in MANUAL_REVIEW? | Ticket state becomes REVIEW and no money moves. The SNS review inbox gets it (`inbox.py $INBOX`), `15_open_reviews.sql` lists it with SLA hours, and `13` does not subtract it (`net_if_review_approved` shows the other case). Gap, said out loud: there is no correction route, so `R-REVIEWED` can't happen in this estate (backlog). |
| Where is the money DECIMAL? | Point 6 above, hop by hop. |
| Who can send to the queue? | Through the API: the usage-plan key (20 rps). Directly: any principal in the account with `sqs:SendMessage`, because there is no queue policy. My replay uses that path. Backlog: a queue policy that allows only the API role and the replay role (reference §6 hop 2). |
| What is the 3 a.m. alarm? | `accelya-m8-<id>-dlq-not-empty` goes to SNS ops-alerts and then the ops inbox; the runbook line is H4 (peek by ID, disposition per message). The poison drill fired it for real: `dlq-not-empty` went ALARM at 19:34:48Z, about 6 minutes after `event.dead_lettering` (19:28:58Z), so detection latency is one alarm period plus the metric delay, not seconds. `oldest-message-age` fired earlier (19:24:50Z). Queue-depth and oldest-message-age alarms cover a stuck consumer. |
| Why a laptop script and not Step Functions or Fargate? | Step Functions is a named non-goal and still needs a Lambda for the CSV check. Fargate is the right production home (backlog), but it needs an ECR repo, a task definition and 2 roles first: 20+ minutes of a 3-hour sandbox for no extra proof. The state file plus verify-then-skip resume covers the laptop's one real risk (dying mid-run). |
| Why copy 4 -> 5 by hand instead of an event? | The m4 manifest is the completion signal: it is written last (`service.py:165` before `:175`), and it is the only place that says the file passed (accepted, balanced, nothing quarantined). Replication has no such gate: it would copy a validated/ object of a file whose manifest later says something is wrong. EventBridge needs a change to a template that `deploy_estate.sh` overwrites. |
| Firehose is at-least-once. Doesn't that break your counts? | That's why counts are `DISTINCT message_id` and decisions are deduped on the whole content: only identical rows merge. |
| How do you know Athena saw every line? | Every query shows `null_archive_lines` and `null_decision_lines`. `ignore.malformed.json` turns a damaged line into an all-NULL row that the ID filters would silently drop, so the guard counts them before any filter. |
| What would NOT survive a replay? | An event older than the 90-day idempotency TTL (`store.py:16`). It would **not** pay twice: ticket state has no TTL, so `decide()` returns R-DUPREFUND, R-DECIDED or R-DUPPENDING. But a second, *different* record would be emitted under the same `decision_id = event_id`, and query 11 would show OVERLAP. `R-INVALID` and `R-CONFLICT` records are never stored, so they would be emitted again. Gate G2 refuses all of these; the reference limits recovery to 90 days and uses correction events. |
| Idempotency vs determinism? | Two claims, kept apart. Replay idempotency is this run and this state: the stored decision wins. Fresh-state determinism is the local test (3/3): same events and same pins give the same decisions, including `R-STALE` for order. The audit (B5) bridges them on real records. |
| How is per-PNR order guaranteed? | FIFO `MessageGroupId = pnr`, plus `R-STALE`: an older event never moves the ticket (`decide.py` `is_stale`). Our run has one event per PNR, so ordering is proven by the golden `R-STALE` case, not by this run (O3, said openly). |
| Your trace: is it per PNR end to end? | Per PNR from the API on (`<run>-<PNR>`). The batch side is per file and per job (`<run>-batch`, `<run>-job`): the honest thin spot. The row link exists as data (`curated_tickets.source_key`, `source_line`), and a per-row m4 log line is in the backlog. |
| At 2,000 cancellations a day? | Not guessed from list prices: `cost_check.py` on 13-Dec found 2 WATCH lines (SageMaker log group retention never expires; m4 bucket has no lifecycle rule) and sized the rest as CHECK lines (Lambda 256 and 512 MB, Fargate 512/1024, SageMaker 2048 MB, 649 empty SQS receives in 24 h). Per-request prices still need the AWS pricing pages. Throughput: the usage plan allows 20 rps; the decider scales by message group. |
| "Your replay only proves the easy, settled state." | True, by design: G1 and G2 refuse an in-flight queue, `emitted=false` and expired items. That makes this a *proof* replay, not a *recovery* replay. Recovery (hop 10, after an incident) relies on the same decider rules, which are covered offline: the re-emit path (`emitted=false` -> `refund.reemitted`, the stored record, never recomputed: `handler.py:172-176`) is in the Day 8 decider tests (35/35). Proving it live needs an injected failure between commit and emit, and that is backlog. |
| "Show me a money control that could fail." | Three controls, with the circularity named. (1) **Two-pipeline fare check**: `14.fare_breaks` compares the curated fare (batch: m4 -> m5) with the archived event fare (real-time: API -> archive), per ticket. Both come from `bookings.json` here; in production they are two systems (PSS ticketing and the cancellation sender). (2) `audit.py` re-derives every amount, and its offline checks show it firing on a changed amount, a pin drift and an unscored APPROVE. (3) The decider *prevents* the defects 11 and 12 detect (5b and the conditional put), so OVERLAP and OVER_FARE cannot be produced through the system. That is why they are detectors of last resort, and why I have not seen them fire live (named gap). |
| "Who closes a review? What happens to R-NOMODEL in production?" | Nobody, in-system: there is no correction route (backlog 5). `inbox.py` is a lab reader that deletes; production needs a review store. A 24 h SLA breach shows in 15 but has no alarm (backlog). `R-NOMODEL` is final per event and goes to MANUAL_REVIEW, so a human decides and no money moves automatically. The warm gate is a lab measure from the laptop; production answers this with provisioned concurrency or an always-warm endpoint, a cost decision. |
| What did the AI get wrong? | The council's first draft (kept in the plan appendix): the high-value pick was limited to class J (it is decided by refund amount); "a re-run picks the same six" was false; a wrong validator call signature; and the warm script's exit code was trusted. Each was caught by checking it against the code. |

## 4. Weak spots I name before the reviewer does

- **Booking is seeded and settlement is projected.** These are the two scope gaps; they are items 1 and 2 of the backlog.
- **The SQL is unverified until the sandbox.** The run sheet runs all five files right after the m10 stack deploy, on
  empty data, to catch syntax before the real run.
- **The batch-side trace is file-level, not PNR-level** (Q&A above), and API Gateway has no access log.
- **11 and 12's defect states (OVERLAP, OVER_FARE) have never fired live**, because the decider prevents them. The only
  detector seen firing is the conflict drill, and it moves no money.
- **No queue policy limits who sends to the queue** (Q&A above).
- **`R-REVIEWED` has no route**, so a review can't be closed in-system.
- **The laptop is the orchestrator**: no laptop, no flow. This is resumable, not highly available.

## 5. Self-score on the 12 checklist rows (target 24/24)

| # | Area | Expected | Evidence to show |
|---|---|---|---|
| 1 | Correctness and scope | 2 | `day8/tests/run_tests.py` decide 24/24, risk 23/23, decider 35/35; determinism 3/3 (both green locally on 13-Dec); seeded and projected scope stated (§1) |
| 2 | Idempotency | 2 | replay 6/6 `refund.duplicate_skipped`, fingerprints equal, verdict UNCHANGED; conflict drill |
| 3 | Ordering | 1-2 | FIFO group = PNR (`day8/template.yaml:427`); golden `R-STALE` (`day10/tests/golden/expected.json`). No live R-STALE in this run (O3): expect a reviewer to give 1 |
| 4 | Money | 2 | DECIMAL chain (point 6); `12` 0 rows; only APPROVE moves money (`13`); audit 6/6 |
| 5 | Reconciliation | 2 | `11`: 6/6 OK, none MISSING, EXTRA or OVERLAP |
| 6 | Traceability | 1-2 | three pieces, said as three: `trace --run <run>` (m4 `-batch`, m5 `-job`, decider), `trace --run <run>-<PNR>` (decider and model, per PNR), and the O2 key query linking the file across m4 and m5. API Gateway has no access logging (`day8/template.yaml:439-445`), so there is no API hop line |
| 7 | Failure paths | 2 | poison drill: retries, `event.dead_lettering`, DLQ 1, disposition; `R-NOMODEL` timeout path in the Day 8 tests |
| 8 | Observability | 2 | `alarms.py`: `dlq-not-empty` in ALARM during the drill, the ops inbox line, runbook H4 |
| 9 | Security | 1-2 | no name or email in events (dropped); scripts print IDs and counts. Gaps named: no queue policy; the PNR is in correlation IDs (LABS's own `<run>-<PNR>` scheme) while `emit.py` masks it in notifications |
| 10 | Cost | 2 | `cost_check.py` output; log retention set; cleanup leaves nothing (`cleanup_day10.sh` last line empty) |
| 11 | HITL | 2 | `inbox.py $INBOX` shows the R-HIGHVALUE review (and the R-CONFLICT drill); `15` lists open reviews with SLA |
| 12 | AI use | 2 | the council and verification record (plan §4, appendices); rejected AI outputs listed in §3 above |

## 6. In scope, and beyond the ask

**Everything uses only what Days 1-9 taught.** No new AWS service, stack, role or Lambda: S3, Lambda, ECS Fargate,
API Gateway, SQS FIFO, DynamoDB, SageMaker, Firehose, SNS, Glue/Athena, CloudWatch.

| Asked by LABS | Done as asked | Added on top (same stack) |
|---|---|---|
| Lab 1: flow + trace | `capstone_flow.py`, `insights.py trace` | frozen events, resumable state file, manifest and curated gates, a warm gate that is actually checked, the copy-hop key query |
| Lab 2: by-ID reconciliation, settlement | SQL 11-15 | content dedup so OVERLAP can fire, malformed-line guard, SLA and conflict listing (H1, H3) |
| Lab 3: replay, prove unchanged | `replay.py` | gates G0-G4, byte-level fingerprints, an Insights wait for every outcome, `--check` mode |
| (not asked) | - | **B5 decision audit** from pins; **B6 fault drills** (conflict, poison); offline self-checks (21); a pre-run SQL smoke test |
