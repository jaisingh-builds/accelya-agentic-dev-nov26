# Day 10 · Module 10 · End-to-end capstone and expert evaluation

Nine days built the pieces. Today they run as one flow: six tickets issued in batch, cancelled in real time,
traced from CloudWatch alone, reconciled by event ID and projected to settlement in Athena, then replayed with nothing
downstream changed.

**Scope, said out loud.** The outline's chain is booking → settlement. In this estate the booking is SEEDED from the
reference data both sides share (no booking events on a queue: Module 6 built the cancellation path), and settlement
is PROJECTED (fare issued minus approved refund, before any remittance is matched). Everything between is real. Those
two links go into your backlog as the next increments.
In the afternoon each of you presents, reviews a peer against the production-readiness checklist, and leaves with
a backlog.

The capstone is pre-wired: you connect what Modules 4 to 8 built. You don't write new services.

| Part | Lab | What you do | Where |
|---|---|---|---|
| Brief | 0 | Sync, branch, deploy the estate and the capstone stack; determinism 3/3 | AWS + local |
| A | 1 | One run: ticket issue → curated → cancellation → decision; trace one PNR | AWS |
| A | 2 | Reconcile by event ID and project settlement: five Athena queries across the flow | AWS |
| A | 3 | Replay the run; count every outcome; prove the downstream state is unchanged | AWS |
| B | 4 | 5-minute walkthrough, peer review against the checklist, trainer critique, backlog | room |
| Close | 5 | Clean up everything; the take-home readiness check | AWS |

Run everything from the repo root. `<id>` is your learner id. Individual work: your own estate, your own evidence, your own branch.

## Lab 0 - sync, branch, deploy (starts the estate while we brief)

```bash
source .venv/bin/activate                      # Windows Git Bash: source .venv/Scripts/activate
source day1/scripts/env.sh <id>
git add day9; git commit -m "m9: $L"; git push # yesterday's work first
git checkout main && git pull
git checkout -b day10-$L
pip install -q -r requirements.txt

export AWS_PROFILE=accelya                     # standard sandbox; keep THIS terminal all day
aws sts get-caller-identity --query Account --output text
bash day9/scripts/deploy_estate.sh $L          # about 13 minutes: m4, m5, m8 in parallel. Last line: ESTATE READY
#   it copies the reviewed Day 4, 5 and 8 code from day9/given/ into day4, day5, day8 (don't commit those copies)
python3 day10/tests/run_tests.py               # determinism 3/3 -> DETERMINISTIC (local: runs the decider just copied)
(cd day10 && sam deploy --template-file template.yaml --stack-name accelya-m10-$L --parameter-overrides LearnerId=$L --no-fail-on-empty-changeset)
#   Successfully created/updated stack - accelya-m10-<id>   (Glue tables + Athena workgroup, under a minute)
source day10/scripts/env.sh $L                 # Day 9's names + capstone: accelya-m10-<id> DB10=accelya_m10_<id> WG10=...
```

## Lab 1 - one run, booking to settlement; trace one PNR

`capstone_flow.py` is the wiring. It turns six bookings into an airline ticket-issue file and pushes it through the
batch processor (Module 4). It copies the validated output to the enrich job's input and runs the job (Module 5).
Then it cancels the same six tickets through the API (Modules 6-8). Every correlation_id starts with the run id.

```bash
python3 day10/scripts/capstone_flow.py --run $L-d10-001
#   booking      6 bookings -> ticket_issue_AI_<today>_<id>-d10-001.csv: <6 PNRs>
#   batch        accepted: validated 6, flagged 0 (correlation <id>-d10-001-batch)
#   wire 4 -> 5  s3://accelya-m4-.../validated/... -> s3://accelya-m5-.../validated/...
#   container    task ...: exit 0 (Essential container in task exited) (correlation <id>-d10-001-job)
#   warm-up      endpoint warmed (Day 8 invoke_model.py --warm)
#   cancel       HTTP 200: 6  (correlation <id>-d10-001-<PNR>)        about 90 s in all
sleep 120
python3 day9/scripts/insights.py trace 30 --run $L-d10-001            # ~50 lines: m4 file.*, m5 job.*, m8 per PNR, in time order
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-<PNR>      # one PNR: its decision (and its score, if an APPROVE)
cp day10/design/m10-trace.template.md day10/design/m10-trace-$L.md   # fill section 1 from the two traces
```

CloudWatch only: no S3 console, no queue console. If a hop is missing from the trace, `insights.py errors 30` names it.

## Lab 2 - reconcile and settle across the whole flow

The m10 stack puts three Glue tables over what the estate already wrote. `archive` and `decisions` are what the
decider received and decided (Modules 6-8). `curated_tickets` is the Module 5 Parquet: what the airline issued.

```bash
python3 day10/scripts/athena10.py day10/sql/11_reconcile.sql --run $L-d10-001          # one row per event ID: all 6 OK
python3 day10/scripts/athena10.py day10/sql/12_over_refund.sql --run $L-d10-001        # 0 rows on a healthy system
python3 day10/scripts/athena10.py day10/sql/13_settlement_adjustment.sql --run $L-d10-001
python3 day10/scripts/athena10.py day10/sql/14_settlement_totals.sql --run $L-d10-001       # gross, refunds, projected net, awaiting
python3 day10/scripts/athena10.py day10/sql/15_open_reviews.sql --run $L-d10-001            # at least the high-value one
bash day9/scripts/queues.sh                    # queue HEALTH (depth 0). It doesn't reconcile a run: query 11's IDs do
# fill section 2 of your trace note. Decisions reach S3 ~60-90 s after the decider: a MISSING row at first = wait.
```

## Lab 3 - replay the archive, prove nothing changes

A replay re-publishes archived events into the queue (reference architecture hop 10, recovery mode), in the order
they were first received. The claim you test: replaying THESE events into THIS state changes nothing downstream
(idempotency). It holds because step 5b finds the stored decision, so every replayed event must become
`refund.duplicate_skipped`, and the claim is only proven once all of them have. Fresh-state determinism (same order,
empty state, pinned versions → same decisions) is a separate claim: the local test.

```bash
python3 day10/scripts/snapshot.py --run $L-d10-001 --save before     # idempotency, tickets, decisions: sha256 each
python3 day10/scripts/replay.py --run $L-d10-001 --dry-run           # 6 would replay, in the order first received
python3 day10/scripts/replay.py --run $L-d10-001                     # 6 sent as rp<id>; it prints the next command
sleep 120
python3 day10/scripts/snapshot.py --run $L-d10-001 --compare before --replay rp<id> --expect 6
#   replay rp<id>: refund.duplicate_skipped 6      (NOT YET: k of 6 -> wait a minute, run it again)
#   idempotency SAME · tickets SAME · decisions SAME -> UNCHANGED
python3 day10/scripts/athena10.py day10/sql/11_reconcile.sql --run $L-d10-001   # still 6 rows, all OK
python3 day10/tests/run_tests.py               # the OTHER claim: fresh-state determinism over every §5 row, 3/3
# fill section 3, then:
git add day10/design && git commit -m "m10 part A: $L trace, reconcile, replay" && git push -u origin day10-$L
```

## Lab 4 - walkthrough, peer review, critique, backlog (Part B)

```bash
cp day10/reviews/m10-walkthrough.template.md day10/reviews/m10-walkthrough-$L.md       # prepare: 5 minutes, evidence only
cp day10/reviews/m10-readiness-review.template.md day10/reviews/m10-review-of-<their-id>.md  # the peer you review
cp day10/reviews/m10-backlog.template.md day10/reviews/m10-backlog-$L.md               # after the trainer's critique
git add day10/reviews && git commit -m "m10 part B: $L walkthrough, review, backlog" && git push
```

| Time | What | How |
|---|---|---|
| 11:45 | Prep (10) | your walkthrough file; rehearse once |
| 11:55 | Review circles (40) | circles of 4, in parallel. Each of you presents 5 min; then 4 min while the other three score it on the 12 rows, with evidence from its branch and live estate |
| 12:35 | Trainer critique (25) | per circle, the top points for each person, from the circle's scores |
| 13:00 | Backlog (15) | items from the scores and the critique; the scope gaps (booking events, remittance) included |
| 13:15 | Cleanup | Lab 5 |

There is no m9 dashboard today (Day 10 doesn't deploy it): show `python3 day9/scripts/alarms.py` and your Day 9
branch for row 8.

## Lab 5 - clean up, then the take-home

```bash
export AWS_PROFILE=accelya                     # a new terminal has no profile: the cleanup would run as someone else
bash day10/scripts/cleanup_day10.sh $L         # m10, then m9 (if any), then m4, m5, m8; the left-overs check prints nothing
git checkout -- day4 day5 day8                 # the given copies
git status                                     # nothing unpushed
```

**Take-home (individual, due within 48 hours):** `day10/takehome/README.md`. Apply the checklist to an architecture you
haven't seen (`day10/takehome/ARCHITECTURE.md`) and push `day10/takehome/readiness-<id>.md`.
