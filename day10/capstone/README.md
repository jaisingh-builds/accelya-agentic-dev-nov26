# Capstone: ticket issue -> curated -> cancellation -> decision -> projected settlement

Scope, said out loud: the booking is **seeded** (the decider's `day8/src/decider/ref/bookings.json`, shared by both sides, no booking
events on a queue) and the settlement is **projected** (fare issued minus approved refund, before any remittance is matched).
Everything in between is the real estate from Modules 4-8. Booking events and remittance matching go into the backlog.

## Run it (after Lab 0: estate deployed, m10 stack deployed, then `source day10/scripts/env.sh $L`)

```bash
export MSYS2_ENV_CONV_EXCL=LG                      # Git Bash only: stops it rewriting $LG (/aws/lambda/...) into a Windows path
python3 day10/capstone/capstone_flow.py --run $L-d10-001                  # Lab 1: the whole flow (about 3 min)
python3 day10/capstone/capstone_flow.py --run $L-d10-001 --from 5         # resume at step 3, 4, 5 or 6 (the chosen tickets are kept)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001                # R2: m4, m5, m8 hops, CloudWatch only
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-<PNR>          # one ticket's decision
for f in 11_reconcile 12_overrefund 13_projected_settlement 14_settlement_totals 15_open_reviews; do
  python3 day10/scripts/athena10.py day10/capstone/sql/$f.sql --run $L-d10-001; done        # Lab 2: R3 + R4
python3 day10/capstone/replay.py --run $L-d10-001                         # Lab 3: R5 (add --dry-run to only list the events)
python3 day10/tests/run_tests.py                                          # determinism 3/3
```

## What is here

| File | What it does |
|---|---|
| `capstone_flow.py` | R1. Picks 6 AI bookings (5 low-risk, 1 high-value), writes `ticket_issue_AI_<date>_<run>.csv`, checks the rows against `validation_rules.json`, uploads to Module 4 with `correlation-id=<run>-batch`, waits for the manifest, copies `validated/` to the Module 5 bucket, runs the Fargate enrich task (`<run>-job`), warms the model, POSTs one cancellation per ticket (`<run>-<PNR>`). |
| `sql/11_reconcile.sql` | R3. Every event ID of the run, matched by ID: OK / MISSING / EXTRA / OVERLAP. |
| `sql/12_overrefund.sql` | R3. No approved refund above the fare (expect 0 rows). |
| `sql/13_projected_settlement.sql` | R4. Per ticket: fare issued - approved refund. MANUAL_REVIEW refunds stay open. |
| `sql/14_settlement_totals.sql` | R4. Gross, approved refunds, projected net, awaiting review. |
| `sql/15_open_reviews.sql` | R4. The refunds waiting for a person. |
| `replay.py` | R5. Replays the run's archived events to the FIFO queue (group = PNR, new dedup id, own correlation id), waits for every outcome, and compares the idempotency table, ticket table and decisions before and after. |
| `runs/` | Evidence written by the scripts: `<run>.json` (the 6 tickets, HTTP codes) and `<run>.replay.json` (before/after, outcomes, verdict). |

Evidence note: `day10/design/m10-trace-vikramsing.md`.

## Result of run `vikramsing-d10-001`

- Module 4: manifest balanced, 6 validated. Module 5: Fargate task exit 0. API: 6 of 6 HTTP 200.
- Reconciliation: 6 of 6 event IDs OK (before and after the replay). Over-refund: 0 rows.
- Projected settlement: gross 115,312.74, approved refunds 27,715.57, net 87,597.17; 1 refund (84,341.99, `R-HIGHVALUE`) awaits review and is not deducted.
- Replay: 6 of 6 `refund.duplicate_skipped`; idempotency, tickets and decisions identical before and after. Verdict `REPLAY IDEMPOTENT`.

## Tests (local, no AWS), against the reviewed code the estate deployed

- `python3 day8/tests/run_tests.py`: decide 24/24, risk 23/23, decider 35/35 (READY TO DEPLOY).
- `python3 day10/tests/run_tests.py`: determinism 3/3 (DETERMINISTIC): same decisions, same sha256, one terminal decision per event.

## Design notes

- **Tickets** are chosen with the model card's formula only to land in the `auto_approve` band; the decider still asks the endpoint.
  A ticket already in the ticket-state table is never reused, so a new run never collides with an old one.
- **Correlation ids:** `<run>-batch` (Module 4), `<run>-job` (Module 5), `<run>-<PNR>` (Modules 6-8), `<run>-replay-<UTC time>` (replay).
- **Money** is `decimal(12,2)` in the queries (the decision's amount is cast from its string); nothing goes through `double`.
- **What a replay legitimately changes:** the archive (step 5a archives every record it receives), so `received` is 2 after a replay.
  The decisions, the idempotency table and the ticket states must not move.

## Backlog (next increments)

1. Booking events on a queue instead of the seeded reference data.
2. Remittance matching, so the projected settlement becomes the real one.
3. Per-ticket correlation on the batch side (hops 1-3 are file-level today).
