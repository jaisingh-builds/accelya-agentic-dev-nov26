# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `dc`  ·  Run: `dc-d10-001`  ·  PNR traced: `BBCJCE`  ·  Ticket: `098-7700000114`

Flow: `python3 day10/capstone/capstone_flow.py --run dc-d10-001` (2026-12-09): 6 AI tickets in
`ticket_issue_AI_2026-12-09_dc-d10-001.csv`, all 6 pass `validation_rules.json` locally and in Module 4
(manifest validated=6, balanced), wired to `$B5`, enrich task `12a9763b21f9440cb730915c0f177806` exit 0, model warmed,
6 cancellations HTTP 200.

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Paste the log line's time, log group and message; the correlation_id is the evidence that it is THIS run.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 07:42:37 | `/aws/lambda/accelya-m4-dc-processor` | `file.received` | `dc-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 07:42:38 | `/aws/lambda/accelya-m4-dc-processor` | `zone.written` (then `file.processed` 07:42:38) | `dc-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 07:43:41 | `/ecs/accelya-m5-dc-enrich` | `job.finished` (`job.started` 07:43:07) | `dc-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 07:44:31 | `/aws/lambda/accelya-m8-dc-refund-decider` | `refund.decided` MANUAL_REVIEW R-HIGHVALUE (`batch.archived` 07:44:31) | `dc-d10-001-BBCJCE` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | – (not scored: R-HIGHVALUE goes to a human before the model; the 5 APPROVEs were, e.g. GEKT3S 07:44:31) | `/aws/lambda/accelya-m8-dc-refund-decider` | `inference.scored` | `dc-d10-001-GEKT3S` |
| 6 | projected settlement: fare - approved refund | (Lab 2, Athena) | – | BBCJCE INR fare 79923.25, MANUAL_REVIEW, approved 0.00, open 79923.25, net 79923.25 | – |

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`dc-d10-001-batch`, `dc-d10-001-job`), hops 4-5 are per PNR.
Making the batch side per PNR would need a log line per row in the processor and the enrich job (or a per-row
correlation_id column). At settlement volumes (millions of rows a day) that is a large log bill for a question Athena
already answers: `curated_tickets.source_key` names the file, the file name carries the run, and the PNR/ticket_number
joins it to the decision. Not worth it: keep the logs file-level, join per ticket in Athena.

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses (all OK? any MISSING / EXTRA / OVERLAP, which IDs) | 6 rows, 6 OK (1 delivery, 1 decision each); 0 MISSING / EXTRA / OVERLAP | Yes: every event ID sent is archived and decided exactly once, matched by ID. Nothing to explain: `queues.sh` shows refund-events, its DLQ and the m4 processor DLQ all at 0 visible / 0 in flight |
| 12 over-refund (expect 0 rows) | 0 rows | Yes: no refund above the curated fare, no currency mismatch, every decision has an issued ticket |
| 13 projected settlement: your PNR's row (fare, decision, refund, projected net) | BBCJCE 098-7700000114 J DEL-BLR, settles 2026-12-18, INR 79923.25, MANUAL_REVIEW R-HIGHVALUE, approved 0.00, open 79923.25, net 79923.25 | Yes: the review is not deducted until a human decides |
| 14 settlement totals: gross, refunds, net, awaiting review | INR: 6 tickets, gross 112979.50, approved refunds 30154.94, net 82824.56, 1 review open (79923.25), 0 not cancelled | Yes: gross - refunds = net (112979.50 - 30154.94 = 82824.56) |
| 15 open reviews | 1: evt-dc-d10-001-BBCJCE, R-HIGHVALUE, INR 79923.25, model refund-risk-v1, age 0 h, over_sla false | Yes: the one high-value ticket chosen to produce a review; "open" = latest decision is MANUAL_REVIEW (H2), within the 24 h SLA |
| 16 refunds by business_date (REFERENCE_ARCHITECTURE hop 8) | 2026-12-09 INR: 5 approved, 30154.94 | Yes: equals 14's approved_refunds |

After the REFERENCE_ARCHITECTURE check (iteration 3): 11's OVERLAP now compares distinct (decision, rule, amount),
because `decision_id = event_id` made the old count always 1; 12 also checks the SUM of approvals per ticket; 14 groups by
settlement_date too. Re-run after two replays: 11 = 6 OK with 3 deliveries each; 12 = 0 rows; 14 = 2026-12-18 INR net 82824.56.

## 3. Replay (Lab 3)

`python3 day10/capstone/replay.py --run dc-d10-001` -> replay `dc-d10-001-replay-075207`

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idempotency 6 `be6be13c873ca04a` · tickets 6 `92d9ad31fa5e6328` · decisions 6 `8685b5fa54d2a3e6` | idempotency 6 `be6be13c873ca04a` · tickets 6 `92d9ad31fa5e6328` · decisions 6 `8685b5fa54d2a3e6` |
| Your replay: events sent | – | 6 (from the archive, MessageGroupId = PNR, new dedup id) |
| Outcomes of THIS replay in the decider log (all of them) | – | 6/6 `refund.duplicate_skipped` at 07:52:09 (`insights.py trace 120 --run dc-d10-001-replay-075207`: 12 lines = 6 `batch.archived` + 6 `refund.duplicate_skipped`, no `refund.decided`) |
| Your reconciliation query: every event ID OK | 6 OK (1 delivery each) | 6 OK (2 deliveries, still 1 decision each) |
| After vs before: verdict | – | UNCHANGED (fingerprints identical, all duplicate_skipped) |
| `day10/tests/run_tests.py`: determinism | 3/3 DETERMINISTIC | 3/3 DETERMINISTIC |

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: the decider keys on `event_id`
+ payload hash in the idempotency table; the archive keeps the body byte for byte, so each replayed event matches its
stored, already-emitted record and is skipped before any state write or emit · fresh-state determinism (local test)
holds because: `decide()` is pure (no clock, no randomness, no AWS) and the reference data is pinned, so the same events
against empty state give the same decisions and fingerprint every time.

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it): a replay after the
idempotency record is gone (expired or a rebuilt table) re-decides with TODAY's rules, reference data and model, so
the decision (and a second notification to payments/review) can differ from the original. The reference
architecture deals with it in three places: the idempotency TTL is 90 days and the recovery replay window is capped
at 90 days, the same horizon (REFERENCE_ARCHITECTURE hop 5 settings and hop 10); every decision record carries its
`pins` (rules_sha256, ref_data_sha256, code_version, model_version), so a re-decision is detectable; and old events
are never re-driven through the money path to correct them: Athena findings become NEW `refund_correction` events
(hop 10 correction mode). My `replay.py` doesn't yet refuse a window older than 90 days (backlog #6).
