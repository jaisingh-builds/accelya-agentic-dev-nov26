# Part B · 5-minute walkthrough (one per participant)

Participant: `<id>`  ·  Run shown: `<id>-d10-001`

Five minutes, five slides' worth, no more. Show evidence (a command and its output), not intentions.

| Minute | What you show | Evidence on screen |
|---|---|---|
| 0-1 | The estate and the scope: one sentence per module; what is seeded (booking) and projected (settlement) | `env.sh` output, `alarms.py` |
| 1-2 | One ticket, issue to projected settlement | the `insights.py trace` output for your PNR + its row in `13_settlement_adjustment` |
| 2-3 | Every event ID accounted for | `11_reconcile` all OK, `12_over_refund` 0 rows |
| 3-4 | Two claims: idempotent replay and determinism | `snapshot.py` 6 of 6 outcomes + UNCHANGED; `determinism 3/3` |
| 4-5 | One thing you'd change before production, and the one AI output you trusted least (and why) | your backlog's top item |

**Questions you should expect from the reviewers:** which step makes the replay safe; what happens to a refund in
MANUAL_REVIEW; where the money is DECIMAL; who can send to the queue; what the 3 a.m. alarm is.
