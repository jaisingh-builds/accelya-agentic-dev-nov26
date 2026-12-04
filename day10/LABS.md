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

You build the capstone: the integration code that connects what Modules 4 to 8 built, the reconciliation and settlement queries, and the replay.

| Part | Lab | What you do | Where |
|---|---|---|---|
| Brief | 0 | Sync, branch, deploy the estate and the capstone stack; determinism 3/3 | AWS + local |
| A | 1 | Build the flow (ticket issue → curated → cancellation → decision); run it; trace one PNR | AWS |
| A | 2 | Write the queries: every event ID accounted for, projected settlement | AWS |
| A | 3 | Write the replay; prove the downstream state is unchanged | AWS |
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

## Part A - build the capstone (Labs 1-3): you write the code

This is the capstone: **you build the integration**. Use your assistant (Devin or Copilot), the code you wrote in
Days 4-8, and the facts below. Put everything you write in `day10/capstone/` on your branch. Evidence goes in
`day10/design/m10-trace-<id>.md` (copy it from `m10-trace.template.md`).

Given: your estate (Lab 0), the m10 Athena tables, `day9/scripts/insights.py` (traces), `day10/scripts/athena10.py`
(runs any `.sql` file in your workgroup, `{run}` becomes the run id), `day9/scripts/queues.sh`.

### Lab 1 - R1 + R2: run the flow end to end, trace one PNR (45 min)

Write `day10/capstone/capstone_flow.py --run <id>-d10-001` that does, in order:

1. **Booking -> ticket issue.** Pick 6 bookings of airline `AI` from `day8/src/decider/ref/bookings.json` (the decider
   knows them). Write `ticket_issue_AI_<YYYY-MM-DD>_<run>.csv` with the Module 4 columns:
   `pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata` (issue_date = today).
   Check the rows pass `day4/src/processor/rules/validation_rules.json` first. Tip: one high-value fare gives you a
   MANUAL_REVIEW to follow.
2. **Module 4.** Upload to `s3://$B4/raw/<file>` with metadata `correlation-id=<run>-batch`. Wait for
   `s3://$B4/manifests/business_date=<today>/<file>.manifest.json`.
3. **Wire 4 -> 5.** Copy the file's `validated/` output from `$B4` to the same key in `$B5`.
4. **Module 5.** `ecs run-task` on cluster `$CL5`, task definition `$TD5`, Fargate, subnet `$SUBNET5`, security group
   `$SG5`, public IP on, container `enrich` with env `CORRELATION_ID=<run>-job`. Wait for STOPPED, exit 0.
5. **Warm the model:** `python3 day8/scripts/invoke_model.py --warm` (a cold endpoint gives R-NOMODEL).
6. **Modules 6-8.** POST one cancellation per ticket to `$API` with headers `x-api-key: $KEY` and
   `X-Correlation-Id: <run>-<PNR>`. The event schema is Day 6's `cancellation-event.v1.json`; `event_id` must be unique.

Then trace (R2), CloudWatch only:

```bash
python3 day9/scripts/insights.py trace 30 --run $L-d10-001          # m4, m5, m8 log groups
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-<PNR>    # one ticket's decision
cp day10/design/m10-trace.template.md day10/design/m10-trace-$L.md  # fill section 1
```

### Lab 2 - R3 + R4: account for every event, project the settlement (20 min)

Write your SQL in `day10/capstone/sql/` and run each with
`python3 day10/scripts/athena10.py day10/capstone/sql/<file>.sql --run $L-d10-001`. Tables in `$DB10`
(partition projection, no crawler):

| Table | Columns | Notes |
|---|---|---|
| `archive` | message_id, correlation_id, sent_timestamp, message_group_id, body · part. ingest_dt | every event the queue received (body = the event JSON) |
| `decisions` | decision_id, event_id, correlation_id, pnr, ticket_number, currency, cancellation_timestamp, schema_version, decision, refund_rule_id, refund_amount, pins · part. ingest_dt | one record per stored decision |
| `curated_tickets` | pnr, ticket_number, airline_name, fare_class, origin, destination, issue_date, fare_amount, currency, agency_iata, flags, business_date, source_key, source_line · part. settlement_date, airline_code | Module 5 Parquet |

You need: (R3) every event ID of your run decided once, or explained (DLQ: `bash day9/scripts/queues.sh`; still in
flight); match by ID, not by count; no refund above the fare. (R4) projected settlement per ticket and in total:
fare issued minus approved refund; MANUAL_REVIEW refunds stay open. Fill section 2 of the note.

### Lab 3 - R5: replay from the archive, prove nothing changed (20 min)

Write `day10/capstone/replay.py`: read your run's events from `s3://$B/archive/` and send them again to the FIFO
queue `$Q` (MessageGroupId = PNR, a NEW MessageDeduplicationId, a correlation_id you can filter on). Then prove the
downstream state didn't change: the decider's log should show `refund.duplicate_skipped` for every replayed event
(`insights.py`), and the idempotency table `$IDEM`, ticket table `$TICKETS` and `decisions/` should be the same before
and after (your choice how: counts, hashes, a diff). Wait for ALL replayed events to have an outcome before you judge.
`python3 day10/tests/run_tests.py` is the other claim (fresh-state determinism). Fill section 3, then push:

```bash
git add day10/capstone day10/design && git commit -m "m10 part A: $L" && git push -u origin day10-$L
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
