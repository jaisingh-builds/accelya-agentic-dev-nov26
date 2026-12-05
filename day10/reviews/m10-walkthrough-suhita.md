# Part B · 5-minute walkthrough (one per participant)

Participant: `suhita`  ·  Run shown: `suhita-d10-001`

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | Four stacks, one line each: m4 batch validation, m5 container enrichment to Parquet, m8 FIFO queue + decider, m10 Athena tables. **Seeded:** the booking (from `bookings.json`). **Projected:** settlement (fare minus approved refund, no remittance). **Missing in my sandbox:** the model endpoint (no `sagemaker:CreateModel`), so decisions fall back to `R-NOMODEL`. Evidence: `alarms.py` output (3 m8 alarms, 0 in ALARM; the m9 dashboard is not deployed today) |
| 1-2 | One ticket, issue to projected settlement | `insights.py trace 30 --run suhita-d10-001-BBCJCE` (`refund.decided`, `R-HIGHVALUE`) and the full run trace (11:48:08 `file.received` -> 11:48:41 `job.finished` -> 11:49:10 `refund.decided`); query 13's row for `BBCJCE`: fare 79923.25, awaiting review 79923.25, projected net 79923.25 |
| 2-3 | Every event ID accounted for | Query 11: 6 event IDs, 6 `OK`, one decision each, matched by ID; query 12: 0 rows (no refund above its fare); query 14 totals checked by hand |
| 3-4 | Two claims: idempotent replay and determinism | `replay.py`: 6 sent, `refund.duplicate_skipped` 6/6, fingerprints identical before and after (idempotency 6, tickets 6, decisions 6); `run_tests.py`: determinism 3/3. I say that my first replay run said `NOT PROVEN` because of a bug in my own verdict code, which I fixed |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | **Change:** the model path. Today 5 of 6 refunds are held for review because the endpoint cannot be created here, so the fallback works but no human-in-the-loop capacity plan exists for it; the top backlog item is a reviewer queue sized for a `R-NOMODEL` day. **Trusted least:** the assistant's first replay verdict (it printed NOT PROVEN with correct numbers); I read the lines, not the verdict, and found the bug was in the judge, not in the system |

**Questions you should expect from the reviewers:** which step makes the replay safe; what happens to a refund in
MANUAL_REVIEW; where the money is DECIMAL; who can send to the queue; what the 3 a.m. alarm is.

Prepared answers (short):
- **Which step makes the replay safe?** Decider step 5b: same `event_id` and same payload hash is `refund.duplicate_skipped`, nothing emitted or written. A different body for a known `event_id` is `R-CONFLICT`, not a silent overwrite.
- **A refund in MANUAL_REVIEW?** The decision record carries the held amount and the rule (`R-HIGHVALUE` or `R-NOMODEL`); it moves no money and is not subtracted in the projection (`awaiting_review`). A person decides (query 15 lists the open ones). The model can hold a refund but never refuse one.
- **Where is money DECIMAL?** `decide()` uses `Decimal` with `ROUND_HALF_UP`; the decision record carries amounts as strings; my SQL casts to `DECIMAL(12,2)`; no float anywhere in `capstone_flow.py` or the queries (fares stay strings in the events).
- **Who can send to the queue?** Callers with the API key through API Gateway (rate limit 20/s, burst 40); the queue is FIFO with the PNR as the message group. My `replay.py` sends directly to the queue with my own sandbox credentials: that is an operator path and would need its own role and audit trail in production.
- **The 3 a.m. alarm?** `accelya-m8-suhita-dlq-not-empty`: a message in the DLQ has failed five times, so one is already a person's problem. The queue-depth and oldest-age alarms are the early warning for the same fault.
