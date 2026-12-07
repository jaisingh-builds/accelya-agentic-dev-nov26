# Lab 1-3 · One ticket, issue to projected settlement (capstone evidence)

Participant: `ganesh`  ·  Run: `ganesh-d10-001`  ·  PNR traced: `WK3DEG`  ·  Ticket: `098-7700000001`

Artifacts for this run are in `day10/capstone/artifacts/ganesh-d10-001/` (collected with `collect_artifacts.py`).

## 1. The trace (CloudWatch only: `insights.py trace`, no S3 or queue console)

One row per hop. Times below are from `artifacts/ganesh-d10-001/01_trace_full.txt`.

| # | Hop (source -> target) | Time (UTC) | Log group | message | correlation_id |
|---|---|---|---|---|---|
| 1 | s3(raw/) -> lambda(processor)  ticket issue received | 18:03:45 | /aws/lambda/accelya-m4-ganesh-processor | `file.received` | `ganesh-d10-001-batch` |
| 2 | lambda(processor) -> s3(validated/)  the ticket validated | 18:03:45 | /aws/lambda/accelya-m4-ganesh-processor | `zone.written` | `ganesh-d10-001-batch` |
| 3 | ecs(enrich) -> s3(curated/)  the ticket curated | 18:04:19 | /ecs/accelya-m5-ganesh-enrich | `job.finished` | `ganesh-d10-001-job` |
| 4 | sqs(refund_events) -> lambda(decider)  the cancellation decided | 18:05:07 | /aws/lambda/accelya-m8-ganesh-refund-decider | `refund.decided` | `ganesh-d10-001-WK3DEG` |
| 5 | lambda(decider) -> sagemaker(refund_risk)  scored (if an APPROVE) | 18:05:07 | /aws/lambda/accelya-m8-ganesh-refund-decider | `inference.scored` | `ganesh-d10-001-WK3DEG` |
| 6 | projected settlement: fare - approved refund | (Athena) | – | q13 row, see §2 | – |

Two things worth saying about this trace:

- Hops 1-3 carry `ganesh-d10-001-batch` and `ganesh-d10-001-job`, not the PNR. That is because the batch side works on files, not tickets — one CSV in, one manifest out. The link between the file and the PNR is the `ticket_number` column, and hop 4 onwards is per PNR. If someone asks how I know hop 1-3 belong to this run: same `-batch`/`-job` suffix on every line, and the manifest's `source_sha256` matches the file I uploaded.
- My traced ticket `098-7700000001` (WK3DEG, fare_class D, 44070 INR) came out **APPROVE / R-BUSINESS**, not MANUAL_REVIEW like I first expected. The model scored it `auto_approve` and 44070 is under the high-value threshold, so the 100% BUSINESS refund went through straight. The MANUAL_REVIEW in this run is a different ticket — see §2, q15. I should have checked the threshold in `policy.json` before picking the "story" ticket. Lesson noted.

Also, one row of my 6 was **quarantined at Day 4**: `098-7700000016` has fare_class `Z`, which is not in the reference fare families, so the referential check moved it to `quarantine/referential/` (manifest says `validated: 5, quarantined: {referential: 1}`). Its cancellation event still went through the queue and got decided `MANUAL_REVIEW / R-UNKNOWN`, which is actually a nice accident — it shows the pipeline coping with a ticket that never issued. It shows up in q11 and q15 but not in settlement, because there is no curated row for it. I count that as correct behaviour, not a bug: you cannot settle a ticket that was never issued.

**Where the trace is thinnest:** hops 1-3 are file- and job-level (`-batch`, `-job`), hops 4-5 are per PNR.
What would it take to make the batch side per PNR too, and is it worth it?

Making it per PNR would mean the Day 4 processor emitting a correlation id per CSV row and propagating it through the manifest, the Day 5 job and into `curated_tickets` as a column. Doable, but it is a schema change on two given services for a demo benefit only. I don't think it is worth it — the file-level id plus the manifest already accounts for every row (validated + quarantined = rows_in, `balanced: true` proves it). Per-PNR tracing matters at the decision hop, where money moves, and that part is already per PNR.

## 2. Reconcile and settle (Lab 2)

| Query | Result | Healthy? (why) |
|---|---|---|
| 11 reconcile by ID: rows, statuses | 6 rows, every `status=OK`, `decision_count=1` (`artifacts/.../03_q11_all_decided.txt`) | Yes — no MISSING, no OVERLAP. Each of the 6 event_ids decided exactly once. (First version of this query also matched the replay's archived copies and showed 12 rows; I added `NOT LIKE '{run}-replay%'` so it counts original events only.) |
| 12 over-refund (expect 0 rows) | 0 rows (`04_q12_over_refunds.txt`) | Yes — no APPROVE refund exceeds `fare_amount` in `curated_tickets`. |
| 13 projected settlement: your PNR's row | WK3DEG / 098-7700000001: fare_issued 44070.00, decision APPROVE, rule R-BUSINESS, approved_refund 44070.00, net 0.00 INR (`05_q13_settlement_pnr.txt`) | Yes — 100% refund on a full-fare BUSINESS ticket nets to zero, which is correct. Full table has 5 rows; the quarantined ticket is absent by design. |
| 14 settlement totals: gross, refunds, net, awaiting review | INR: 5 tickets, fare issued 64223.98, approved refund 59595.99, net 4627.99, open_reviews 0, approved 4, rejected 1 (`06_q14_settlement_total.txt`) | Yes for issued tickets. `open_reviews` shows 0 here only because this query joins `curated_tickets` and the one MANUAL_REVIEW ticket was quarantined — it is counted correctly in q15 instead. |
| 15 open reviews | 1 row: LBPZKB / 098-7700000016, MANUAL_REVIEW, R-UNKNOWN, refund 0.00, `original_fare` empty because it never issued (`07_q15_open_reviews.txt`) | Yes — and it reached a human: `python3 day8/scripts/inbox.py $INBOX` printed `decision=MANUAL_REVIEW refund_rule_id=R-UNKNOWN pnr=LB****` (`09_inbox.txt`). |

Decision mix for the run, from q11: APPROVE x4 (R-BUSINESS, R-FLEX x2, R-SAVER), REJECT x1 (R-NOSHOW on the no_show ticket), MANUAL_REVIEW x1 (R-UNKNOWN). All six event IDs accounted for.

## 3. Replay (Lab 3)

| Check | Before | After |
|---|---|---|
| Before: idempotency / tickets / decisions (your fingerprint) | idem_items=6, ticket_items=6, decision_lines=6 | idem_items=6, ticket_items=6, decision_lines=6 |
| Your replay: events sent | – | 6 events re-sent from `s3://accelya-m8-ganesh-refund-data-891377148467/archive/` with fresh `MessageDeduplicationId`s, correlation prefix `ganesh-d10-001-replay` |
| Outcomes of THIS replay in the decider log (all of them) | – | 6 x `refund.duplicate_skipped`, one per PNR — visible in `01_trace_full.txt` lines for `ganesh-d10-001-replay-*` at 18:19 |
| Your reconciliation query: every event ID OK | – | q11 still shows 6 rows all `OK` after the replay |
| After vs before: verdict | – | UNCHANGED |
| `day10/tests/run_tests.py`: determinism | – | 3/3 -> DETERMINISTIC (`10_determinism.txt`) |

The before/after counts come from `replay.py`'s snapshot: DynamoDB `scan Select=COUNT` on the idempotency and ticket tables, plus a count of decision lines in `decisions/` for this run's correlation ids. Numbers above are idem=6 / tickets=6 / decisions=6 on both sides.

Full DLQ check (`08_dlq_counts.txt`): refund-events fifo 0 visible / 0 in flight, refund-events-dlq 0/0, m4 processor-dlq 0/0. Nothing dead-lettered in this run.

Alarms (`08_alarms.txt`): 3 alarms on the m8 stack all OK, 0 in ALARM.

**The two claims, kept apart:** replay idempotency (this run, this state) holds because: the decider's step 5b looks up `event_id` in the DynamoDB idempotency table, compares the stored `payload_sha256` with the incoming payload, sees `emitted=true`, logs `refund.duplicate_skipped` and returns before touching the ticket table or Firehose. Fresh-state determinism (local test) holds because: `decide()` is a pure function — same event + same ticket + same booking + same ref data gives the same Decision, no clock, no randomness — and the golden stream produces the same sha256 fingerprint across three independent runs including a full replay.

**What would NOT survive a replay** (one thing, and where the reference architecture deals with it):

A replay where the payload under the same `event_id` is *different*. That is not a duplicate — the hash check in 5b fails and the decider emits `MANUAL_REVIEW / R-CONFLICT` plus a `refund.conflict` warning. So state does change, on purpose: someone mutated an event under a known id, and the design refuses to silently pick one. The reference architecture (§5b) treats event_id + payload hash as the identity of a decision, not event_id alone. Everything else about a byte-identical replay is a no-op by design.

## Design notes — why I built it this way

People ask why `capstone_flow.py` is one sequential script and not Step Functions or an EventBridge pipeline. Short answer: the capstone asks for the *flow* and the *evidence*, and a script gives me both with the least new surface area.

- Sequential, not parallel: each step genuinely depends on the last (no manifest → nothing to copy; no curated data → pointless to post cancellations). `asyncio` would add complexity for zero benefit since nothing overlaps anyway.
- Polling with backoff instead of EventBridge events: the given services already signal completion through S3 manifests and DynamoDB state, so waiting on those is the smallest change that works. EventBridge would be the production answer (bus rule on manifest write → trigger next step), and it is on my backlog.
- One run_id as the correlation root, with `-batch`, `-job`, `-<PNR>`, `-replay-<ts>` suffixes per hop: it made `insights.py trace --run` answer "show me everything" with one flag, and it is what let me prove replay idempotency by filtering on the replay prefix alone.
- Decimal everywhere money appears, PII stripped in the log helper itself rather than trusting each call site, and `no_show_flag` used to force a real REJECT instead of hoping the data gives one. Small choices, but they are the difference between rows 4, 9 and 12 scoring 2 or 1.
- The two scope limits are real: booking is seeded from `bookings.json` and settlement is projected (fare − approved refund), not matched to a BSP remittance. Both are item 1 and 2 in `day10/reviews/m10-backlog-ganesh.md`.

Artifact index: `01_trace_full.txt` (whole run + replay), `02_trace_pnr_WK3DEG.txt` (per-PNR), `03–07` SQL outputs, `08_alarms.txt`, `08_dlq_counts.txt`, `09_inbox.txt`, `10_determinism.txt`, `MANIFEST.json`.
