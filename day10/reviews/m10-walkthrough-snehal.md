# Part B · 5-minute walkthrough 

Participant: `snehal`  ·  Run shown: `snehal-d10-001`
Date - 9th Dec 2026


| Minute | What I show | Evidence on screen |
|---|---|---|
| 0-1 | **Estate and scope.** Batch (m4 Lambda: raw CSV to validated/quarantine/manifest), container (m5 Fargate: validated CSV to curated Parquet), events + model (m8: API Gateway, FIFO SQS, decider Lambda, SageMaker refund-risk), analytics (m10: Athena over archive, decisions and curated tickets). **Seeded:** the booking (six AI bookings from the decider's reference data, no booking events). **Projected:** settlement (fare minus approved refund, no remittance matched). | `source day10/scripts/env.sh $L` output; `python3 day9/scripts/alarms.py` |
| 1-2 | **One ticket, issue to projected settlement.** PNR `373FLL` (ticket 098-7700000021): received and validated by the processor under `snehal-d10-001-batch`, curated by the enrich job under `snehal-d10-001-job`, scored and decided under `snehal-d10-001-373FLL` (APPROVE, R-FLEX). Projected net 0.00, because FLEX refunds 100%. | `insights.py trace 30 --run $L-d10-001-373FLL`; the 373FLL row of `sql/13_projected_settlement.sql` |
| 2-3 | **Every event ID accounted for.** Six events sent, six decisions, matched by event ID, all `OK`. Over-refund query returns 0 rows. Totals: gross 124,737.25, approved refunds 37,729.00, projected net 87,008.25, 84,078.25 held for review. | `athena10.py sql/11_reconcile.sql` and `12_over_refund.sql`, `14_settlement_totals.sql` |
| 3-4 | **Two claims, kept apart.** Replay idempotency: 6 events sent again, 6 of 6 outcomes `refund.duplicate_skipped`, idempotency / tickets / decisions fingerprints identical before and after. Determinism: `run_tests.py` 3/3. | `python3 day10/capstone/replay.py --run $L-d10-001`; `python3 day10/tests/run_tests.py` |
| 4-5 | **What I'd change before production:** the model endpoint's cold start (first warm-up call about 6.8 s, the decider gives the model 2 s, so a cold endpoint turns APPROVEs into R-NOMODEL reviews). **The AI output I trusted least:** `replay.py` and the five SQL files: they were drafted with an AI assistant and had never run against AWS before my run. I checked them against things I could verify: the three replay fingerprints, and the totals add up by hand (124,737.25 - 37,729.00 = 87,008.25). | `day10/reviews/m10-backlog-snehal.md`, item 3 |

**Questions I expect from the reviewers, and my answers:**
- *Which step makes the replay safe?* Step 5b in the decider. Every event ID has an idempotency record with the payload hash and `emitted = true`; the same hash logs `refund.duplicate_skipped` and returns before the model, the ticket update or the emit. My replay sends the archived body unchanged, because a changed body would be R-CONFLICT.
- *What happens to a refund in MANUAL_REVIEW?* The ticket moves to state REVIEW, the refund is NOT deducted in the projection (`awaiting_review`), and it stays open in `sql/15_open_reviews.sql` (here: 6DP5J9, R-HIGHVALUE, 84,078.25) until a person decides. The weakness: no reviewer outcome is stored, so I can't close it in a query (backlog item 4).
- *Where is the money DECIMAL?* `decide.py` uses `Decimal` with ROUND_HALF_UP; refunds are strings in the decision record; Parquet and Glue use `decimal(12,2)`; my queries `CAST(refund_amount AS DECIMAL(12,2))` and never use `double`.
- *Who can send to the queue?* In the reference architecture: the API Gateway integration role and the replay task role. In my run `replay.py` sent with my own learner credentials, which is a lab shortcut and is in my backlog (item 5).
- *What is the 3 a.m. alarm?* The m8 `dlq-not-empty` alarm (anything on the dead-letter queue), with `oldest-message-age` and `queue-depth` behind it. I show `alarms.py` and my Day 9 branch for the runbook lines.

**NOTE on AI use:** I drafted this walkthrough with Devin (an AI assistant) from the output of my own run, then reviewed and edited it. The figures come from my terminal output.
