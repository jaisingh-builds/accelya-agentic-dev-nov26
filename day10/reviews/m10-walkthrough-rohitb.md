# Part B · 5-minute walkthrough (rohitb)

Participant: `rohitb`  ·  Run shown: `rohitb-d10-001`  ·  Evidence files: `day10/runs/evidence/` (local), quoted in
`day10/design/m10-trace-rohitb.md`. Evidence from the sandbox run of 13-Dec-2026.

| Minute | What I show | Evidence on screen |
|---|---|---|
| 0-1 | **Estate and scope.** m4 validates the batch file, m5 curates it to Parquet, m8 decides each cancellation (FIFO per PNR, idempotent, risk model), m10 is the Athena view. Booking is **seeded** from the reference data the decider trusts; settlement is **projected** (fare minus approved refund). Both are backlog items 1 and 2. | `env.sh` output; `alarms.py` (3 alarms, all OK before the drills) |
| 1-2 | **One ticket, issue to settlement.** One PNR: `file.received` and `zone.written` (`-batch`), `file.read` and `job.finished` (`-job`), then `refund.decided` and `inference.scored` (`-<PNR>`). The copy hop is proven by the same S3 key in m4 and m5 logs. Then its row in `13`. | `trace_3SW8NN.txt`, `copy_hop.txt`, `q13.txt` |
| 2-3 | **Every event ID accounted for.** `11`: 6 expected IDs, all OK, matched by ID, not count. `12`: 0 rows. The guard columns show 0 damaged lines. Then the **attack**: a tampered resend becomes `R-CONFLICT`, money unchanged, flagged in 11 and 15. | `q11.txt` (6 OK), `q12.txt` (`rows=0`), `q11_drill.txt` + `q15_drill.txt` (R-CONFLICT, conflicts 1) |
| 3-4 | **Two claims, kept apart.** Replay: 6/6 `refund.duplicate_skipped`, and byte-level fingerprints of IDEM, TICKETS and `decisions/` are equal, so UNCHANGED. Determinism: 3/3 locally. Bridge: `audit.py` re-derives all 6 decisions from the archive plus the pinned rules, 6/6 MATCH. | `replay.txt` (UNCHANGED), `run_tests.py` 3/3, `audit.txt` (6/6 MATCH) |
| 4-5 | **Before production:** a queue policy so only the API and the replay role can send, and the replay as a Fargate task with its own scoped role (no laptop). **The AI output I trusted least:** the council's first pick rule, "high-value = class J". The rule is the refund amount, so classes C and D qualify too, and I caught it against `decide.py`. | backlog items 3-4 |

**Ready answers** (full table in `day10/design/m10-defence-rohitb.md` §3):
- **Replay safety:** decider step 5b plus the conditional transaction.
- **MANUAL_REVIEW:** state REVIEW, no money moves; it is listed in 15 with an SLA, and 13 does not subtract it.
- **DECIMAL:** end to end; the only float is a model feature.
- **Who can send to the queue:** the API with its key, plus any IAM principal in the account, because there is no queue
  policy (a gap; backlog item 3).
- **The 3 a.m. alarm:** `dlq-not-empty` to the ops inbox, fired for real by the poison drill: ALARM 19:34:48Z, about 6 min after the dead-lettering, and the ops inbox got the alarm messages.
