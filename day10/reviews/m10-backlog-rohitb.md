# Part B · Improvement backlog (rohitb)

Participant: `rohitb`. Draft before the trainer critique; trainer and peer items get added after it.

| # | Item | Source (peer review line / trainer / self) | Area | Effort (S/M/L) | Before production? |
|---|---|---|---|---|---|
| 1 | Booking events on a queue (search -> offer -> PNR -> ticket issue), replacing the seeded booking | scope | integration | L | yes |
| 2 | Remittance matched for capstone tickets (Day 5 `settlement_recon`) against a real BSP file, replacing projected settlement. A synthetic file made from our own numbers was rejected as circular (plan §3.4) | scope | money | M | yes |
| 3 | SQS queue policy: only the API integration role and the replay role may `SendMessage` (today any principal in the account with the action can) | self, row 9 (ref §6 hop 2) | security | S | yes |
| 4 | Replay as the reference hop-10 Fargate task with its own role (archive read, queue send, IDEM/TICKETS GetItem), no laptop | self, plan S4 | reliability | M | yes |
| 5 | A correction route (`/corrections`, schema `event_type` correction, `R-REVIEWED`) so a reviewer can close a MANUAL_REVIEW in the system; 13 already has the hook | self, row 11 | HITL / money | M | yes |
| 6 | The 4 -> 5 seam event-driven: EventBridge on the m4 manifest, a copier with the same gate function | self, plan S2 | integration | M | no |
| 7 | Settlement queries as named views or a daily CTAS snapshot for finance audit | self, plan S3 | money / audit | S | no |
| 8 | `audit.py` as a scheduled job over every day's decisions (not one run), alarm on any MISMATCH or PIN_DRIFT | self, bonus B5 | money / observability | S | no |
| 9 | A per-row trace on the batch side (one m4 log line per ticket with its PNR) | self, trace note | traceability | S | no |
| 10 | Verify the open IAM questions with a deny test: `logs:GetQueryResults` resource scoping, Glue catalog ARN, Athena `s3:GetBucketLocation` | self, plan 4b | security | S | yes |
| 11 | Cost WATCH 1: the SageMaker endpoint log group never expires. Decision: set retention to 7 days like the decider log, in the m8 template | self, row 10 (`cost_check.py` 14-Dec) | cost | S | yes |
| 12 | Cost WATCH 2: the m4 bucket has no lifecycle rule, so every file is kept forever. Decision: move `raw/` to cheaper storage after 30 days and expire after 90, as m5 and m8 already do | self, row 10 (`cost_check.py` 14-Dec) | cost | S | yes |
| 13 | `capstone_flow.py` writes JSON log lines with the Day 2 contract keys, checked by `check_logs.py` (HITL review scored Observability 1) | self, `HITL_REVIEW-capstone_flow.md` | observability | S | no |

**From workshop to production, the three changes we would make first:**
1. **Multi-account, CI/CD:** separate dev, test and prod accounts, and deploy only from a pipeline (SAM in CodePipeline),
   with the golden tests, the determinism test and `test_capstone.py` as gates. No laptop deploys.
2. **SLOs with alarms on them:** decision latency p99, DLQ age, and reconciliation (11 run daily) with any non-OK as an
   alarm, each with a runbook line.
3. **Least privilege, proven:** one role per hop (items 3, 4, 10), checked with a deny test, not by reading the policy.

**The prompt that worked best this course, and why:** a council prompt that gave each analyst one decision, the sandbox
limits, the files to cite, and a fixed scoring rubric (7 criteria, 1-5), followed by a critic checking every claim
against the code. What made it better: constraints and an expected output shape, then an independent check. The critic
caught real errors the analysts had made (listed in the plan's appendix).
