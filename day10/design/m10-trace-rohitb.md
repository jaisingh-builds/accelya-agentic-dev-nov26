# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `rohitb`  ·  Run: `rohitb-d10-001`  ·  PNR traced: `3SW8NN` (APPROVE) and `C8WD2F` (high value)  ·  Ticket: `098-7700000164`

Run date 13-Dec-2026 (UTC), sandbox estate `accelya-m4/m5/m8/m10-rohitb`. Evidence files are in `day10/runs/evidence/`
(local, gitignored); the lines below are copied from them. Account IDs are left out on purpose.

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. The correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 18:48:24 | `/aws/lambda/accelya-m4-rohitb-processor` | `file.received` | `rohitb-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 18:48:24 | same | `zone.written` | `rohitb-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 18:48:57 | `/ecs/accelya-m5-rohitb-enrich` | `job.finished` | `rohitb-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 18:49:36 | `/aws/lambda/accelya-m8-rohitb-refund-decider` | `refund.decided` | `rohitb-d10-001-3SW8NN` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 18:49:36 | same | `inference.scored` | `rohitb-d10-001-3SW8NN` |
| 6 | projected settlement: fare - approved refund | Lab 2 | Athena | query 13 row: fare 8,748.25, approved 8,748.25, net 0.00, `REFUND_APPROVED` | - |

The high-value PNR `C8WD2F` has `refund.decided` at 18:49:36 and **no** `inference.scored`: `R-HIGHVALUE` is already a
MANUAL_REVIEW and never reaches the model (correct, `risk.should_score`).

**The 4 -> 5 copy hop, proven from CloudWatch alone** (query over the m4 and m5 log groups, filter on the run prefix and the
file name): m4 `zone.written` at 18:48:24 under `rohitb-d10-001-batch` with key
`validated/business_date=2026-12-13/ticket_issue_AI_2026-12-13_rohitb-d10-001.csv`, then m5 `file.read` at 18:48:57
under `rohitb-d10-001-job` with the same key. (`copy_hop.txt`)

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`-batch`, `-job`), hops 4-5 are per PNR, and API Gateway
has no access log, so there is no line for the API hop. Making the batch side per PNR would take one m4 log line per
ticket with its PNR; the link already exists as data (`curated_tickets.source_key` and `source_line`). I judge it
worth doing before production (backlog item 9), not for this lab: it changes reviewed m4 code.

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses | 6 rows, all `OK`; `original_rows` 1, `replay_rows` 0, `conflicts` 0; guard columns 0 / 0 | yes: every expected event ID has exactly one terminal decision; nothing MISSING, EXTRA or OVERLAP |
| 12 over-refund (expect 0 rows) | `rows=0` | yes: no approved refund above a fare; 11 shows the scope is not empty |
| 13 projected settlement: PNR `3SW8NN` | fare 8,748.25 INR, `APPROVE R-FLEX`, refund 8,748.25, projected net 0.00, `fare_matches_event` true | yes: FLEX refunds 100 % |
| 14 settlement totals (INR, settlement day 2026-12-18) | 6 tickets, gross 159,852.21, refunds approved 74,677.97, projected net 85,174.24, `fare_breaks` 0, open reviews 1 (84,341.99), not decided 0 | yes: 159,852.21 - 74,677.97 = 85,174.24, and the batch fare equals the event fare on all 6 tickets |
| 15 open reviews | 1 `H1_REVIEW`: `C8WD2F`, `R-HIGHVALUE`, 84,341.99, 0.1 h open, SLA not breached; no `H3_CONFLICT` | yes: the high-value ticket is the only open review (the review inbox received it) |

The five queries ran on the first try on Athena (smoke test on empty data, then the real run): `sql_smoke.txt`.
Decisions: 5 x `APPROVE` (`R-SAVER` 1, `R-FLEX` 3, `R-BUSINESS` 1), all scored `auto_approve`; 1 x `MANUAL_REVIEW R-HIGHVALUE`.

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| idempotency (6 items) / tickets (6 items) / decisions objects (per-key sha256 and listing) | recorded in `rohitb-d10-001-rp1.before.json` | `rohitb-d10-001-rp1.after.json`: equal; table counts equal |
| Your replay: events sent | - | 6, group = PNR, dedup `rp-rohitb-d10-001-rp1-<event_id>`, correlation `rohitb-d10-001-rp1-<PNR>` |
| Outcomes of THIS replay in the decider log (all of them) | - | 6 x `refund.duplicate_skipped`, 0 other outcomes |
| Your reconciliation query: every event ID OK | 6 OK, `replay_rows` 0 | 6 OK, `replay_rows` 1 on every row; decision, rule and amount unchanged |
| After vs before: verdict | - | `UNCHANGED` (`replay.py` exit 0) |
| `day10/tests/run_tests.py`: determinism | - | 3/3 `DETERMINISTIC` (local) |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because decider step 5b finds the stored
event_id with the same `payload_sha256` and `emitted = true`, and only logs; the conditional transaction makes
"decided once" atomic. I sent the archived body unchanged with a new dedup ID, and the gates refused to start unless
the queues were empty and every event was settled. Fresh-state determinism (local test) holds because `decide()` is a
pure function of the event, the ticket state and the pinned reference data, and the golden set (including `R-STALE`)
gives the same decisions on 3 runs.

**What would NOT survive a replay:** an event older than the 90-day idempotency TTL (`store.py:16`). It would not pay twice
(ticket state has no TTL: `R-DUPREFUND` / `R-DECIDED` / `R-DUPPENDING`), but a second, different record would be emitted
under the same `decision_id`, which query 11 shows as `OVERLAP`. `R-INVALID` and `R-CONFLICT` records are never stored,
so they would be emitted again. Gate G2 refuses all of these. The reference architecture limits recovery to 90 days and
uses correction events beyond that.

## 4. Beyond the brief (bonus B5 audit, B6 drills)

| Check | Result |
|---|---|
| `audit.py`: re-derive every decision from the archived event, the hash-checked pins and the recorded model score | 6/6 `MATCH` (rules `93d7bf2bd2f8`, reference data `bbb0343e2aa4`), before and after the drills |
| Conflict drill: `29GCSP` resent with timestamp +1 s (same event_id, different hash) | decider `refund.conflict` WARNING at 19:17:02; query 11 row `OK` with `conflicts` 1, decision unchanged (`APPROVE R-SAVER` 2,496.74); query 12 `rows=0`; query 15 one `H3_CONFLICT`; the review inbox received `R-CONFLICT` (PNR masked); audit 6/6 |
| Poison drill: unknown ticket | see section 5 |

## 5. Poison drill and disposition

| Step | Evidence (UTC, 13-Dec-2026) |
|---|---|
| Unknown ticket sent (`drl-rohitb-d10-001-1`, correlation `rohitb-d10-001-dl1-DRILL1`) | 19:16:53, HTTP 200 |
| `event.retrying` (`BookingNotFound`) x4, every 3 minutes (visibility 180 s) | 19:16:58, 19:19:58, 19:22:58, 19:25:58 |
| `event.dead_lettering` on the 5th receive | 19:28:58 |
| `oldest-message-age` alarm | ALARM 19:24:50, back to OK 19:34:50 |
| `dlq-not-empty` alarm | ALARM 19:34:48, about 6 minutes after dead-lettering (alarm period plus metric delay) |
| Ops inbox | 6 alarm messages read (`inbox_ops.txt`) |
| Disposition: one verified delete by `drill.py --dispose --yes` | the single message with our correlation id deleted at about 20:37, 0 other messages touched; `queues.sh` shows the DLQ at 0 |
| `dlq-not-empty` after the delete | still ALARM at 20:38 (the metric lags one period); it returns to OK on its own, not re-checked before the sandbox ended |

The decision to delete was taken by a three-lens council (evidence, safety, time and cost): 2 of 3 voted to delete now.
