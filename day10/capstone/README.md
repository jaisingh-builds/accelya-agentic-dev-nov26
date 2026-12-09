# Capstone: ticket issue -> curated -> cancellation -> decision -> projected settlement

Scope, said out loud: the booking is **seeded** (the decider's `ref/bookings.json`, shared by both sides) and the
settlement is **projected** (fare issued minus approved refund, no remittance matched). Everything in between is the
real estate from Modules 4-8. Booking events and remittance matching go into the backlog.

## Run it (after Lab 0: estate deployed, m10 stack deployed, `source day10/scripts/env.sh $L`)

```bash
python3 day10/capstone/capstone_flow.py --run $L-d10-001 --plan-only   # local only: picks, validates, expected decisions
python3 day10/capstone/capstone_flow.py --run $L-d10-001               # Lab 1: the whole flow (~5-8 min)
python3 day9/scripts/insights.py trace 30 --run $L-d10-001             # R2: m4, m5, m8 hops
python3 day9/scripts/insights.py trace 30 --run $L-d10-001-<PNR>       # R2: one ticket's decision
for q in 11_reconcile 12_over_refund 13_settlement_by_ticket 14_settlement_totals 15_open_reviews; do
  python3 day10/scripts/athena10.py day10/capstone/sql/$q.sql --run $L-d10-001; done   # Lab 2 (wait 60 s for Firehose)
python3 day10/capstone/replay.py --run $L-d10-001 --tag rp1 --dry-run  # Lab 3: read + "before" fingerprint only
python3 day10/capstone/replay.py --run $L-d10-001 --tag rp1            # Lab 3: replay, wait, after, verdict
python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run $L-d10-001  # still all OK, deliveries 2
python3 day10/tests/run_tests.py                                       # the other claim: fresh-state determinism
```

`runs/<run>.json` is the plan (written once and re-used so a re-run sends byte-identical events), and
`runs/<run>-<tag>.replay.json` is the replay evidence (before/after fingerprints, every outcome, the verdict).

## The six stories (one ticket each, distinct PNRs, unused tickets)

| story | booking | expected |
|---|---|---|
| flex, flex2 | FLEX class, small fare | APPROVE R-FLEX (model: auto_approve) |
| saver | SAVER class | APPROVE R-SAVER, 75 % |
| business | BUSINESS, 36k-49.5k INR (refund below the 50k threshold) | APPROVE R-BUSINESS, or R-RISK if the model holds it |
| highvalue | BUSINESS, fare >= 55k INR | MANUAL_REVIEW R-HIGHVALUE: the open review to follow |
| noshow | SAVER, `no_show_flag: true` | REJECT R-NOSHOW |

Expected decisions come from the decider's **own** `decide()` and `risk.features()` with the model card formula,
so "expected vs actual" is a real check.

## Identifiers (the whole trace hangs on these)

| hop | correlation_id | other key |
|---|---|---|
| raw/ upload -> processor | `<run>-batch` (S3 metadata `correlation-id`) | file `ticket_issue_AI_<date>_<run>.csv` |
| enrich task | `<run>-job` (env `CORRELATION_ID`) | curated `source_key` contains `<run>` |
| API -> SQS -> decider | `<run>-<PNR>` (`X-Correlation-Id`) | `event_id = <run>-<PNR>`, FIFO group = PNR |
| replay -> SQS -> decider | `<run>-<tag>-<PNR>` | dedup id `<event_id>-<tag>` |

## Service boundaries this code adds (docs/service-boundary-6q.md)

| Hop | 1 Push/pull | 2 Sync/async | 3 Payload | 4 Role | 5 Failure | 6 Corr. ID |
|---|---|---|---|---|---|---|
| laptop -> s3(raw/) | push | sync PUT; processing async (poll the manifest, 180 s) | Module 4 CSV header (F-01) | learner: `s3:PutObject` raw/* | pre-validated locally; manifest not accepted/balanced -> stop | S3 metadata `<run>-batch` |
| s3(B4 validated/) -> s3(B5 validated/) | push (CopyObject) | sync | the validated CSV, same key | learner: Get on B4 validated/*, Put on B5 validated/* | copy is idempotent: re-run | the key carries `<run>`; the job's own id is `<run>-job` |
| laptop -> ecs(enrich) | push (RunTask) | async; waiter <= 10 min | env overrides only | learner: `ecs:RunTask` on the task def + `iam:PassRole` on its roles | exit != 0 or unbalanced manifest -> stop, trace `<run>-job` | env `CORRELATION_ID` |
| laptop -> API -> sqs | push | sync 200 = queued; decision async | cancellation-event v1 (Day 6) | API key + usage plan; API role `sqs:SendMessage` | 5xx/network: retry 3x (safe: API dedups on event_id) | header `X-Correlation-Id` -> SQS attribute |
| s3(archive/) -> sqs (replay) | push | async; wait on log outcomes, 600 s | the archived body, byte-identical | learner: `s3:GetObject` archive/*, `sqs:SendMessage` on $Q | any outcome other than duplicate_skipped -> verdict CHANGED | SQS attribute `<run>-<tag>-<PNR>` |
