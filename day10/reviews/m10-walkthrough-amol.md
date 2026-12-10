# Part B · 5-minute walkthrough

Participant: `amol`  ·  Run shown: `amol-d10-001`

| Minute | What I show | Evidence on screen |
|---|---|---|
| 0-1 | Estate: m4 batch Lambda, m5 Fargate enrich, m8 API -> FIFO -> decider (+ SageMaker score), m10 Athena. Scope: booking seeded, settlement projected | `source day10/scripts/env.sh amol` · `python3 day9/scripts/alarms.py` |
| 1-2 | KT9YF9 (high value), issue to projected settlement | `insights.py trace 30 --run amol-d10-001-KT9YF9` + its row in `13_settlement.sql` |
| 2-3 | Every event ID accounted for | `11_reconcile.sql`: 6/6 OK · `12_over_refund.sql`: 0 rows · totals: gross 150941.48, approved 64099.73, net 86841.75, 77329.50 awaiting review |
| 3-4 | Replay changes nothing; determinism | `replay.py`: 6/6 `refund.duplicate_skipped`, fingerprints identical -> UNCHANGED · determinism 3/3 · Day 8 tests 24/24, 23/23, 35/35 |
| 4-5 | Before production: booking events on a queue + matched remittance. AI output I trusted least: below | `m10-backlog-amol.md` item 1 |

**HITL, in one line:** every MANUAL_REVIEW (R-HIGHVALUE, R-RISK, R-RISKHIGH, R-NOMODEL) goes to the review inbox
(SNS -> SQS). No money moves until a person approves it, and `15_open_reviews.sql` lists what is still waiting.

**The AI output I trusted least:** the assistant's Day 7 decider logged the R-INVALID decision without
`event_id`. The tests passed, but the live story check couldn't find the decision. I rejected that output and
fixed it in `da3d7eb`, and since then I check log lines against the contract, not just the test score.

**Expected questions, short answers:**
- *What makes the replay safe?* Step 5b: same event_id and payload hash, already emitted -> skip.
- *What happens to a MANUAL_REVIEW?* It stays open in the review inbox and in `15_open_reviews`. It isn't paid and isn't deducted.
- *Where is money DECIMAL?* Python `Decimal` in `decide()`, strings in the record, `DECIMAL(12,2)` in Athena.
- *Who can send to the queue?* API Gateway through `accelya-m8-amol-api-sqs-role`, which only allows `sqs:SendMessage` on the events queue (`day8/template.yaml:378-389`). Replay sends with my sandbox credentials, so production would need a dedicated replay role.
- *The 3 a.m. alarm?* `accelya-m8-amol-dlq-not-empty`: "read the trail, fix, THEN redrive" (`day8/template.yaml:328-342`).
- *Does a reviewer only see reviews?* Yes. The review inbox's SNS subscription filters on `decision: MANUAL_REVIEW` (`day8/template.yaml:287-295`).
