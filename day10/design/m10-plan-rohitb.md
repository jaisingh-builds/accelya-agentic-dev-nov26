# Day 10 capstone: plan and design (rohitb)

Status: **design for my review**. Updated 11-Dec-2026 after a 6-agent council: 5 analysts, one per open stack decision,
argued for and against every option, and 1 critic checked them against AGENTS.md, the sandbox limits, the reference
architecture and the code. Every choice below is a proposal until I have checked its reason. Nothing has run on AWS
yet. No code is written until I approve this design. A second check of this document by 3 independent readers
(citations, requirements and consistency, money and safety) found 42 issues, no blockers; all are fixed here (see the
appendix).

---

## 1. Day 10 in one page

**The story.** Six AI tickets are issued in a batch file, then cancelled one by one in real time. Every ticket is
followed from CloudWatch alone, every cancellation event is accounted for by its ID, and the money is projected to
settlement in Athena. Then the cancellations are replayed and we prove nothing downstream changed.

**What is real and what is not.** Everything between booking and settlement is real code from Days 4-8. Two ends
are not:
- **Booking is seeded.** There are no booking events. The 6 tickets come from `day8/src/decider/ref/bookings.json`,
  the reference data the decider already trusts.
- **Settlement is projected.** It is "fare issued minus approved refund". No remittance is matched against it.

Both gaps go into the backlog as the next increments.

**What I build** (all in `day10/capstone/`, evidence in `day10/design/m10-trace-rohitb.md`):

| Lab | Requirement | I write | Proof |
|---|---|---|---|
| 1 | R1 run the flow, R2 trace one PNR | `capstone_flow.py` | `insights.py trace` output: m4, m5, m8 lines for my run |
| 2 | R3 every event ID accounted for, R4 projected settlement | `sql/11`-`15_*.sql` | Athena results: every ID `OK`, 0 over-refunds, totals |
| 3 | R5 replay changes nothing | `replay.py` | every replayed event `refund.duplicate_skipped`; state fingerprint before = after |
| - | Determinism (fresh state) | nothing: given test | `run_tests.py` 3/3, **already green locally on 10-Dec** |

**Given, not mine:** the estate (`deploy_estate.sh`: m4, m5, m8), the m10 stack (3 Glue tables plus an Athena
workgroup, no data of its own), `athena10.py`, `insights.py`, `queues.sh`, `inbox.py`, the determinism test.

**Part B** (walkthrough, peer review circles, trainer critique) was a classroom session. I can still write the
walkthrough and the backlog files. A peer review needs a peer's `day10-*` branch.
**Take-home:** a readiness review of `day10/takehome/ARCHITECTURE.md` (baggage compensation). It is local only and
needs no sandbox.

---

## 1a. Inventory: 13 components, 30 hops

The whole system in the problem statement (Day 10 R1-R5 plus the reference architecture) has **13 components**.
**9 already exist**: Days 1-9 built them, and Lab 0 deploys them from the reviewed code. **4 are mine to build.**
**4 documents** sit on top of them.

**Already built: reuse, don't rebuild.** Section 4.1 gives the reason for each stack. Changing them would break the
given estate, because `deploy_estate.sh` copies the reviewed code back on every deploy.

| # | Component | Stack | Built on |
|---|---|---|---|
| R1 | Booking source (seeded) | `bookings.json` reference data | Day 7-8 |
| R2 | Batch processor m4 | S3 `raw/` -> Lambda -> `validated/`, `quarantine/`, `manifests/` | Day 3-4 |
| R3 | Enrichment job m5 | ECS Fargate, image in ECR -> curated Parquet | Day 5 |
| R4 | Ingest API + queue | API Gateway (direct SQS integration) -> SQS FIFO + DLQ | Day 6 |
| R5 | Refund decider | Lambda + DynamoDB (idempotency, ticket-state) | Day 7 |
| R6 | Risk model | SageMaker Serverless endpoint | Day 8 |
| R7 | Event outputs | Firehose -> S3 `archive/`, `decisions/`, `inference/`; SNS review inbox | Day 6-8 |
| R8 | Analytics layer m10 | Glue tables (partition projection) + Athena workgroup | Day 10, given |
| R9 | Observability | logging contract, correlation IDs, Logs Insights, alarms | Day 1-2, 9 |

**To build: the capstone.** Stacks chosen in section 4.

| # | Component | Requirement | Stack (section 4) | Contains |
|---|---|---|---|---|
| B1 | Flow orchestrator `capstone_flow.py` | R1 + R2 | Python + boto3 on my laptop | ticket file and pre-check, upload and wait, the 4 -> 5 wiring, run the job and wait, warm the model, send the cancellations |
| B2 | Reconciliation queries (`11`, `12`) | R3 | Athena SQL files, `athena10.py` | every event ID decided once; no over-refund |
| B3 | Settlement queries (`13`, `14`, `15`) | R4 + HITL H2 | Athena SQL files, `athena10.py` | per ticket, totals, open reviews |
| B4 | Replay and proof `replay.py` | R5 | Python + boto3 on my laptop | resend from the archive; state fingerprint before and after |

**To write (no code):** the trace note (`m10-trace-rohitb.md`), the walkthrough, the backlog, and the take-home
readiness review.

**Hops: 30 in total, 18 of them new.** Every new hop has its six service-boundary answers in section 4b. Of the 12
existing hops, 6 (hops 11-16) are answered in reference architecture §6-§7; the batch, container, analytics and
observability hops (3, 4, 8, 17, 22, 23) were answered in the Day 4, 5, 9 and 10 materials. The council and the
design check added 7 hops that the first draft missed (marked `a`/`b`, plus 24).

| # | Hop | New? | From |
|---|---|---|---|
| 1 | `bookings.json` -> capstone_flow (read) | **new** | B1 |
| 1a | capstone_flow -> DynamoDB `$TICKETS` (Scan: exclude used tickets) | **new** | B1 |
| 2 | capstone_flow -> S3 m4 `raw/` (put + correlation metadata) | **new** | B1 |
| 3 | S3 `raw/` -> m4 processor (S3 event, async) | - | Day 4 |
| 4 | m4 processor -> S3 `validated/`, `quarantine/`, `manifests/` | - | Day 4 |
| 5 | capstone_flow -> S3 m4 `manifests/` (poll) | **new** | B1 |
| 6 | S3 m4 `validated/` -> S3 m5 `validated/` (the 4 -> 5 wiring) | **new** | B1 |
| 7 | capstone_flow -> ECS `run-task` enrich, wait for STOPPED | **new** | B1 |
| 7a | capstone_flow -> S3 m5 curated manifest (was my file consumed?) | **new** | B1 |
| 8 | enrich -> S3 m5 `validated/` read, `curated/` write | - | Day 5 |
| 9 | capstone_flow -> SageMaker (warm) | **new** | B1 |
| 10 | capstone_flow -> API Gateway `POST /cancellations` | **new** | B1 |
| 11 | API Gateway -> SQS FIFO (group = PNR, dedup = event_id) | - | Day 6 |
| 12 | SQS FIFO -> decider (event source mapping; 5 receives -> DLQ) | - | Day 6-7 |
| 13 | decider -> DynamoDB idempotency + ticket-state | - | Day 7 |
| 14 | decider -> SageMaker score (1 s + 2 s) | - | Day 8 |
| 15 | decider -> Firehose -> S3 `archive/`, `decisions/`, `inference/` | - | Day 6-8 |
| 16 | decider -> SNS -> review inbox (MANUAL_REVIEW) | - | Day 7 |
| 17 | S3 `archive/`, `decisions/`, `curated/` -> Glue -> Athena | - | Day 10 given |
| 18 | me -> Athena (`athena10.py` + my SQL) | **new** | B2, B3 |
| 19 | replay -> S3 `archive/` read | **new** | B4 |
| 20 | replay -> SQS FIFO send | **new** | B4 |
| 20a | replay -> SQS queue depth, `$Q` and `$DLQ` (quiet gate) | **new** | B4 |
| 20b | me -> `$DLQ` read-only peek (only if 11 shows MISSING, O1) | **new** | B2 |
| 21 | replay -> DynamoDB + S3 `decisions/` listing (fingerprint) | **new** | B4 |
| 21a | replay -> Logs Insights (wait for every replay outcome) | **new** | B4 |
| 22 | m4, m5, m8 logs -> CloudWatch Logs -> Insights trace | - | Day 9 |
| 22a | me -> Insights over LG4 + LG5: the copy-hop key query (O2) | **new** | R2 trace |
| 23 | CloudWatch alarms -> SNS ops-alerts -> ops inbox | - | Day 8-9 |
| 24 | capstone_flow, replay <-> local run files (`day10/runs/`, `day9/runs/.sent`): reads and writes | **new** | B1, B4 |

---

## 2. The flow, hop by hop (what each day contributes)

```mermaid
flowchart LR
  BK["bookings.json (seeded, Day 7-8 ref)"] --> F["capstone_flow.py (my laptop)"]
  ST[("day10/runs/run.json state")] <--> F
  F -->|"2. CSV, meta correlation-id=run-batch"| R4[("m4 bucket raw/")]
  R4 --> P["m4 processor Lambda (Day 4)"]
  P --> V4[("m4 validated/ + manifest")]
  V4 -->|"5. manifest gate"| F
  F -->|"6. copy same key, verify sha256"| V5[("m5 bucket validated/")]
  F -->|"7. ecs run-task, CORRELATION_ID=run-job"| E["m5 enrich Fargate (Day 5)"]
  V5 --> E --> C[("m5 curated/ Parquet")]
  F -->|"9. warm, under 2 s"| M["risk model (Day 8)"]
  F -->|"10. POST, X-Correlation-Id=run-PNR"| AG["API Gateway (Day 6)"]
  AG --> Q["SQS FIFO, group = PNR (Day 6)"]
  Q --> D["refund decider (Day 7) + risk model (Day 8)"]
  D --> A[("archive/")]
  D --> DC[("decisions/")]
  A --> ATH["Athena m10 (Day 5 + 10)"]
  DC --> ATH
  C --> ATH
  RP["replay.py (my laptop)"] -.->|"19. read originals"| A
  RP -.->|"20. same body, dedup rp-..., cid run-rpK-PNR"| Q
  RP -.->|"21. fingerprint before/after"| DC
```

| Day | What it gives the capstone | Where it shows up |
|---|---|---|
| 1-2 | Logging contract, correlation IDs, refund rules, reference architecture | every log line I trace; the decision codes |
| 3 | Validation rules (19 rules, file business date) | I validate my CSV with them before upload |
| 4 | Batch processor: raw, validated, quarantine, manifest | hops 2-5, `file.received`, `zone.written`, the manifest gate |
| 5 | Containerised enrich job, curated Parquet, Athena runner | hops 7-8, `job.finished`, the `curated_tickets` table, `athena10.py` |
| 6 | API, FIFO queue, event schema, archive, DLQ | hops 10-12, the `archive` table, the replay source |
| 7 | Decider, ticket state machine, idempotency, decisions | `refund.decided`, `refund.duplicate_skipped`, the `decisions` table |
| 8 | Risk model, `R-NOMODEL` fallback, EMF, review inbox | `inference.scored`; warm the model first; `inbox.py` for the review |
| 9 | Insights traces, alarms, IAM and cost review | `insights.py trace`; `alarms.py`, `cost_check.py` for the walkthrough |

The six answers for every new hop are in **section 4b**.

---

## 3. The four deliverables, designed

### 3.0 Conventions shared by all four

The critic found that the five analysts each used a different state file, replay ID and exit code. These are the
single versions.

**Run ID:** `rohitb-d10-NNN` (pattern `^[a-z0-9]+-d10-[0-9]{3}$`, at most 29 characters). The fixed 3 digits stop one
run ID being a prefix of another (`-001` vs `-0010`). 29 characters keep `evt-<run>-<PNR>` inside the event_id limit
of 40 (`cancellation-event.v1.json`, `^[A-Za-z0-9-]{1,40}$`).

**Identifiers** (all checked against `^[A-Za-z0-9._:-]{1,64}$`, `docs/logging-contract.json:19`; the m4 handler and
the decider use the same pattern, `day4/src/processor/handler.py:16`, `day8/src/decider/handler.py:67`):

| ID | Value | Set where | Longest |
|---|---|---|---|
| batch correlation ID | `<run>-batch` | S3 object metadata `correlation-id` on the upload | 20 |
| job correlation ID | `<run>-job` | ECS env `CORRELATION_ID` | 18 |
| event correlation ID | `<run>-<PNR>` | header `X-Correlation-Id` -> SQS attribute (`day8/template.yaml:427`) | 21 |
| event ID | `evt-<run>-<PNR>` | in the event body | 25 |
| replay ID | `<run>-rp<k>` (k = 1, 2, ...) | `replay.py` | 18 |
| replay correlation ID | `<run>-rp<k>-<PNR>` | SQS message attribute `correlation_id` | 25 |
| replay dedup ID | `rp-<replay_id>-<event_id>` (reference hop 10) | `MessageDeduplicationId` | 47 (limit 128) |

**Telling originals from replays** (one rule, used by the SQL and by `replay.py`):
- original: `correlation_id` matches `^<run>-[A-Z0-9]{6}$`
- replay: `correlation_id` matches `^<run>-rp[0-9]+-[A-Z0-9]{6}$`

The `<run>-rp<k>-` placement makes `trace.query`'s substring match useful: `--run <run>` returns everything,
`--run <run>-<PNR>` returns the original only, and `--run <run>-rp1-` returns that replay only (the trailing hyphen
stops `rp10`-`rp19` matching).

**One run state file:** `day10/runs/<run>.json` (gitignored: `.gitignore:23`). `capstone_flow.py` writes it;
`replay.py` and the trace note read it. It holds the run ID, the frozen business date, the file name and its sha256,
the 6 tickets, the 6 exact event bodies as sent, every HTTP code, the ECS task ID and which steps are done. It holds no
API key and nothing from it is printed except IDs and counts. The replay writes `day10/runs/<replay_id>.lock`,
`.before.json`, `.after.json` and `.sent.json` (hashes and IDs only).

**Exit codes**

| Code | `capstone_flow.py` | `replay.py` |
|---|---|---|
| 0 | flow done, 6 events queued | `UNCHANGED`: 6/6 skipped and all three fingerprints equal |
| 1 | unexpected AWS error | unexpected AWS error |
| 2 | bad arguments or environment; state from another UTC day | bad arguments or environment |
| 3 | - | refused before sending (a gate failed) |
| 4 | - | `CHANGED` or `INCOMPLETE` |
| 10 | pick or local pre-check failed (nothing sent to AWS) | - |
| 11 | m4: upload, manifest timeout or manifest gate | - |
| 12 | 4 -> 5 copy or its check | - |
| 13 | m5: run-task, exit code, or my file not consumed | - |
| 14 | model not warm | - |
| 15 | API refused an event (any 4xx except 429) | - |
| 16 | API retries exhausted (network, 429, 5xx); re-run the same run ID the same day | - |

### 3.1 `capstone_flow.py --run rohitb-d10-001`

Reuses `day9/scripts/traffic.py` (`used_tickets`, `cancellation`, `container`), the Day 4 validator
(`day4/src/processor/validator.py`), `day8/scripts/invoke_model.py` (`call`), and from the decider its pure
`decide.decide`, `ref_data.load_ref` and `contract.validate`. Imports, not copies. It never calls `traffic.events()`, because that re-picks on every call
(`traffic.py:61-63`).

| Step | Does | Checks | Stops with |
|---|---|---|---|
| 0 Start | Loads `day10/runs/<run>.json` if it exists. | State from another UTC day: the business date and `issue_date = today` (LABS) no longer hold. No state file, but the m4 manifest for today's file of this run already exists: the run ID was used elsewhere (state lost), and a re-pick would give new bodies for old event IDs, so `R-CONFLICT`. | exit 2, "use a new run id" |
| 1 Pick (first run only) | Excludes tickets already used (`$TICKETS` via `used_tickets`, plus `day9/runs/.sent`) **and their PNRs**. Keeps airline AI, a known fare family, journey at least business date + 2, distinct PNRs. Seeded with `random.Random(run)`. Mix, classified by the decider's own pure `decide.decide(event, fresh ticket, booking, ref)` (Decimal, ROUND_HALF_UP, threshold from `policy.json`; imported, not copied): **1 `R-HIGHVALUE`**, **1 `R-SAVER`**, **4 `R-FLEX` or `R-BUSINESS`**. Freezes in the state file: the 6 tickets, one synthetic `agency_iata` (an 8-digit code from the Day 3 sample file; `bookings.json` has none), and the 6 event bodies: `traffic.cancellation(ticket)` minus `passenger_name` and `contact_email`, `event_id = evt-<run>-<PNR>`, `cancellation_timestamp` = UTC now, taken once. | Each body passes the v1 schema locally (`contract.validate`, fastjsonschema 2.21.2 is installed). | exit 10 |
| 2 File | `day10/runs/ticket_issue_AI_<date>_<run>.csv`, the 9 Module 4 columns, `issue_date` = business date, `fare_amount` copied as the booking's string. | Day 4 `classify`, unpacked as at `service.py:39-40` (`fr, rules, _ = load_rules(...)`, `ref, _ = load_ref(...)`) and called as at `service.py:127-128` with `records = list(csv.DictReader(...))` (dicts, not lists: the rules use `row.get`). Every row routes to validated or flagged; none quarantined. | exit 10 |
| 3 m4 | Skips the upload if the manifest already holds this file's sha256. Else `put_object raw/<file>` with metadata `correlation-id=<run>-batch`. | Polls the manifest every 5 s, up to 420 s: 3 attempts of up to 60 s (`day4/template.yaml:99,111`) plus Lambda's waits between async retries, which the repo does not state (unverified, about 1 and 2 min). Exit 11 is resumable: a re-run finds the manifest and skips the upload. Accepts only `source_sha256` = my file. Gate: `file_route = accepted`, `balanced`, `rows_in = 6`, `validated + flagged = 6`, `duplicates = 0`, nothing quarantined. A different `correlation_id` is a warning (the trace loses m4). | exit 11, prints `queues.sh` and the trace command |
| 4 Wire 4 -> 5 | Key K = `validated/business_date=<date>/<file>`. If K exists in `$B5` with the same sha256: skip. If it exists with a different sha256: never overwrite. Else `copy_object` from `$B4` to `$B5`, same key. | Re-reads `$B5`/K: sha256 equal, metadata `correlation-id = <run>-batch`. Prints one evidence line. | exit 12 |
| 5 m5 | `traffic.container(run)`: run-task with `CORRELATION_ID=<run>-job`. It returns the string `run-task failed: <reason>` instead of raising (`traffic.py:109-110`): that prefix is exit 13 before any wait. Skipped on a resume when the curated manifest already says `<run>-job` (a 404 there means the job has not run yet). | Waiter `tasks_stopped` (10 s x 48, at most 8 min); container `enrich` exit code 0 (meaning of 2, 3, 4, 1 from `enrich.py`). Then the curated manifest: `correlation_id = <run>-job`, `balanced`, and the partition `settlement_date=<Friday after the issue week>/airline_code=AI` exists. Exit 0 alone proves nothing: 21 seed files mean "no input" can never fire. | exit 13 with `stoppedReason` |
| 6 Warm | Always, also on a resume: warmth lasts minutes. 2 rounds of 5 parallel `invoke_model.call`. | Round 2: every call succeeds **and** takes under 2000 ms, the decider's model timeout (`deploy_estate.sh`, `ModelTimeoutMs=2000`). Otherwise wait 20 s and warm once more. `invoke_model.py --warm` itself returns 0 even when every call fails (`invoke_model.py:45-51`), so its exit code is not used. | exit 14, nothing POSTed |
| 7 POST | First appends the 6 tickets to `day9/runs/.sent` (only now: a failure before this step must not burn scarce tickets). Then one POST per frozen event, sorted by PNR, only events without a recorded 200. Headers `Content-Type: application/json` (the integration maps only that type, `day8/template.yaml:417,423`), `x-api-key`, `X-Correlation-Id: <run>-<PNR>`; timeout 15 s. | Network error, 429 (usage plan 20 rps, burst 40, `day8/template.yaml:445,457`) or 5xx: retry the **same bytes**, 3 attempts, 2 s then 4 s. Safe: FIFO dedup on event_id for 5 min, then decider step 5b skips the same payload. Every code goes into the state file. | any other 4xx: exit 15, no retry; retries exhausted: exit 16 |
| 8 Next | Prints the trace commands, a reminder to wait 2 min (Insights and the 60 s Firehose buffer), the Athena commands, and `inbox.py $INBOX`. | A 200 means queued, not decided. Lab 2 checks the decisions. | - |

**Resume, same run ID:** only on the same UTC day. Steps 3-5 are verified and skipped if they hold; step 6 always
runs; step 7 sends only events without a 200. There is no "start over" flag: use a new run ID.

**Why freeze the events:** a resent event with a new `cancellation_timestamp` has a different `payload_sha256`, and
the decider records `R-CONFLICT` (`handler.py:161-167`). A frozen body makes every resend a harmless duplicate.

**Offline self-checks** (no AWS): the pick (mix via `decide.decide`, exclusions, journey window, distinct PNRs, the
`agency_iata` passing R-09), the CSV passing
`classify`, the 6 bodies passing the schema, ID lengths, the manifest gate as a pure function.

### 3.2 Queries (`day10/capstone/sql/`, run with `athena10.py <file> --run <run>`)

Five single-statement SELECTs. No views, CTAS or DDL, so nothing is left for cleanup. Each file repeats the CTEs it
needs.

**Common rules**
1. **Scope by ID, not by time.**
   - Run tickets: `curated_tickets` where `airline_code = 'AI'` and `regexp_like(source_key, '_{run}\.csv$')`. The
     file name keeps the run ID through m4 and m5 (`service.py:156`, `enrich.py:121`); this excludes the seeded
     fixture tickets.
   - Expected event IDs: the union of `'evt-{run}-' || pnr` per run ticket (one ticket per PNR, section 3.1
     step 1), the event IDs in the run's original archive rows, and decisions whose `event_id` matches
     `^evt-{run}-[A-Z0-9]{6}$`. The union catches an event that was sent but whose ticket never reached curated.
   - Archive: originals and replays by the two regexes in 3.0.
   - Decisions: by `event_id` in the expected set or `ticket_number` in the run tickets, **never by correlation ID
     alone**. A re-emit carries the stored original ID (`handler.py:172`); an `R-CONFLICT` carries the sender's ID
     (`handler.py:162`).
2. **Partitions** (both are string columns, `day10/template.yaml:44,119`):
   `ingest_dt >= date_format(current_date - interval '3' day, '%Y-%m-%d')`;
   `settlement_date BETWEEN date_format(current_date - interval '14' day, '%Y-%m-%d') AND
   date_format(current_date + interval '14' day, '%Y-%m-%d')`. Wide on purpose: the ID scoping
   does the precision, so Lab 2 can run a day or two after Lab 1. Whether projection prunes on a `current_date`
   expression is unverified; the 100 MB workgroup cut-off bounds the cost either way.
3. **Dedup on the whole content, not on the ID.** Firehose is at-least-once, and a re-emit repeats the stored
   record unchanged, so identical rows are the only legitimate duplicates. Dedupe on (decision_id, decision,
   refund_rule_id, refund_amount, currency). Deduping on `decision_id` alone would merge two *different* decisions
   for one event and hide exactly the defect OVERLAP must show. An event's terminal decision is the row with
   `decision_id = event_id`. `R-CONFLICT` rows (`<event_id>-conflict-<sha8>`) are never terminal and never money.
   Archive rows are counted by `DISTINCT message_id`.
4. **Money:** `CAST(refund_amount AS DECIMAL(12,2))` (a string column); `fare_amount` is already `decimal(12,2)`.
   `CAST`, not `TRY_CAST`: fail loudly. Never `DOUBLE`. Always grouped by currency.
5. **Guard:** `ignore.malformed.json` turns a damaged line into an all-NULL row (`day10/template.yaml:51,84`), which
   the ID filters would silently drop. So every file also shows, over the partition range and before any ID
   filter, `count_if(message_id IS NULL)` for archive and `count_if(decision_id IS NULL)` for decisions. Both are
   never NULL in a well-formed line (an `R-INVALID` record has a NULL `event_id` but a `decision_id`).

| File | Answers | Logic | Healthy result |
|---|---|---|---|
| `11_reconcile.sql` | R3: every event ID decided once | One row per expected event ID, plus any decision on a run ticket that is not expected. Columns: event_id, pnr, ticket_number, original_rows and replay_rows (`count(DISTINCT message_id)`), archive_lines (`count(*)`, a hint only), distinct_terminal (`count(DISTINCT (decision, refund_rule_id, refund_amount))` over rows with `decision_id = event_id`), decision, refund_rule_id, refund_amount, conflicts, status, explain. Status, first match wins: **OVERLAP** (distinct_terminal > 1: a money defect); **NO_ISSUE** (an event of the run with no curated ticket); **EXTRA** (a decision on a run ticket whose event ID is not the run's, or a terminal decision with no original archive row); **MISSING** (no terminal decision; explain: no archive row = "not received: check the flow's HTTP code"; archive_lines >= 5 = "hint: DLQ, confirm with `queues.sh` and O1"; else "in flight or buffered: wait 2 min, `queues.sh`"); **OK** (archived, exactly one terminal decision; conflicts > 0 adds "R-CONFLICT open, see 15"). | 6 rows, all OK, conflicts 0 |
| `12_over_refund.sql` | No refund above the fare | Decisions in scope by the same event ID set as 11. One row per content-deduped APPROVE (rule 3), then per ticket: approved = `sum(CAST(refund_amount AS DECIMAL(12,2)))` (never `SUM(DISTINCT amount)`, which would merge two equal refunds). Returns tickets with `OVER_FARE`, `REFUNDED_TWICE` (more than one APPROVE event, or two different APPROVE contents for one event), `CURRENCY_MISMATCH`, or `NO_ISSUE_RECORD` (an approved refund on a ticket with no curated row). | 0 rows |
| `13_settlement.sql` | R4 per ticket | Run ticket joined to its decisions on the expected event ID (`'evt-{run}-' \|\| pnr`), because an `R-INVALID` record has no ticket_number; `R-INVALID` counts as NO_REFUND. Per ticket: fare, approved refund (APPROVE terminal only), **open review** (latest MANUAL_REVIEW whose rule moves the ticket to REVIEW: `R-HIGHVALUE`, `R-RISK`, `R-RISKHIGH`, `R-NOMODEL`, `R-FAREMISMATCH`, `R-UNKNOWN`, with no later `R-REVIEWED`), open review amount (0.00 for `R-FAREMISMATCH`/`R-UNKNOWN`, so `amount_known = false`), `projected_net = fare - approved refund` (**reviews are not subtracted**), `net_if_review_approved`. Status: `REFUND_APPROVED`, `OPEN_REVIEW`, `NO_REFUND`, `NOT_DECIDED`. | 1 OPEN_REVIEW (the high-value ticket), the rest REFUND_APPROVED. More reviews if the model flags a ticket: still correct. |
| `14_settlement_totals.sql` | R4 in total | 13 grouped by `GROUPING SETS ((settlement_date, airline_code, currency), (currency))`: tickets, gross issued, refunds approved, projected net, `fare_breaks` (tickets whose curated fare differs from the archived event fare: the batch and real-time pipelines checked against each other), open reviews and their amount, not decided. Never sums across currencies. | fare_breaks = 0, not_decided = 0 |
| `15_open_reviews.sql` | HITL H2 and H3 | `H1_REVIEW` rows: the open reviews of 13, opened at (first original archive row), hours open, `sla_breached` (> 24 h, reference §5a), duplicate requests (later `R-DUPPENDING`). `H3_CONFLICT` rows: every `R-CONFLICT` for the run's IDs. | at least the high-value review; no conflicts |

**One fact the SQL has to live with:** `R-REVIEWED` cannot happen in this estate. The schema's `event_type` allows
`cancellation` only, there is no `/corrections` route, and `decide.py` has no correction branch. Every MANUAL_REVIEW
stays open; the `R-REVIEWED` clause is a one-line hook for later.

**Lab 2 order:** wait 2 min after the last POST, run 11 first, then 12-15. On MISSING: `queues.sh`, then 11 again
after 2 minutes.

### 3.3 `replay.py --run rohitb-d10-001`

The reference architecture's hop 10 (recovery mode), run from my laptop instead of Fargate (decision S4).

| Step | Does | Stops with |
|---|---|---|
| 0 Reserve | `replay_id = <run>-rp<k>`, k = 1 + the highest k already in `day10/runs/`. Reserved by creating `day10/runs/<replay_id>.lock` exclusively, so an attempt that aborted never hands its k (and its dedup IDs) to the next one. | exit 2 |
| 1 Read | Lists `s3://$B/archive/ingest_dt=<d>/` for the last 3 UTC days; gunzips and parses each JSON line (a bad line aborts, it is not skipped). Keeps **originals only** (regex in 3.0). Dedupes by event_id, keeping the earliest row by `sent_timestamp` and its `body` string verbatim. Two different bodies for one event_id: stop (the original run already had a conflict). Sorts by (pnr, cancellation_timestamp, event_id). | exit 3 |
| 2 Gates | **G0** the event set equals the state file's events with HTTP 200 (else wait 90 s for Firehose, read once more). **G1** `$Q` and `$DLQ` are empty (visible + in flight = 0). **G2** every event_id has an `$IDEM` item with `emitted = true`. **G3** every event_id is a `decision_id` in `decisions/` (Firehose has flushed). **G4** sha256 of the canonical archived body = the item's `payload_sha256` (the decider's own formula, `handler.py:87-88`). | exit 3, nothing sent |
| 3 Before | Fingerprint, using the low-level client (no float or Decimal conversion): per key, sha256 of the canonical JSON of the `$IDEM` item (by event_id) and the `$TICKETS` item (by ticket_number), `GetItem` with `ConsistentRead`; plus the sorted (Key, ETag, Size) listing of `decisions/ingest_dt=<d>/` for the read days and of the **whole** `firehose-errors/decisions/` prefix (its error type comes before the day, `day8/template.yaml:153`). Saves hashes only to `<replay_id>.before.json`. Taken right before the first send. | exit 1 |
| 4 Send | One `send_message` per event, in sorted order, no threads: `MessageBody` = the archived body **unchanged**, `MessageGroupId` = PNR, `MessageDeduplicationId` = `rp-<replay_id>-<event_id>`, attribute `correlation_id = <replay_id>-<PNR>`. Records MessageId and SequenceNumber. | send error: exit 1 after printing how many were sent |
| 5 Wait | Logs Insights on the decider group every 20 s, up to 8 min: `filter correlation_id like '<replay_id>-' and message in [refund.duplicate_skipped, refund.reemitted, refund.decided, refund.conflict, event.dead_lettering, event.rejected]`, counted by event_id and message. `event.retrying` is not an outcome: keep waiting. | timeout: `INCOMPLETE` |
| 6 Settle | Waits until 90 s after the last outcome (the 60 s Firehose buffer), then G1 again. | - |
| 7 After | Same fingerprint, per-key diff; the `decisions/` days are recomputed up to now, so a record written after UTC midnight is not missed. **UNCHANGED** only if every event has exactly one `refund.duplicate_skipped` and all three digests are equal. Otherwise **CHANGED** (with each differing key and its log outcome) or **INCOMPLETE** (event IDs with no outcome). Never prints UNCHANGED by default. | exit 4 |
| 8 Witness | I re-run `11_reconcile.sql`: status, decision and refund columns must be unchanged; only `replay_rows` goes up by 1 per event. | - |

**Why each choice:**
- **New dedup ID:** the queue has `ContentBasedDeduplication: false` (`day8/template.yaml:254`) and the original used
  `event_id` (`:427`). Reusing it inside the 5-minute window makes SQS drop the replay silently: no decider line, no
  proof.
- **Unchanged body:** step 5b compares `payload_sha256`. A changed value gives `R-CONFLICT`, a new decision record and
  a `refund.conflict` warning. Sending the archived string unchanged is the simplest guarantee.
- **Same group (PNR):** FIFO serialises the replay behind any original still in flight, so the decider never reads
  one PNR twice at once.
- **The gates:** an original still in flight or in the DLQ would make the replay *decide* it. Money stays safe (still
  one decision per event_id), but state changes and the "unchanged" proof would be false: that is recovery, not a
  no-op. `emitted = false` would re-emit; a hash mismatch would record a conflict.
- **What may change legitimately:** nothing on the skip path (`handler.py:168-171` is a read plus a log line).
  `expires_at` is set once on Put; ticket state changes only on a commit; Firehose only adds keys. `archive/` is left
  out on purpose: step 5a archives every received record, replays included.

**What would not survive a replay** (trace note section 3): an event older than the 90-day idempotency TTL
(`store.py:16`), or an `R-INVALID`/`R-CONFLICT` record (never stored in IDEM), would be decided or emitted again.
Gate G2 refuses them here; the reference limits recovery to 90 days and uses correction events (hop 10).

**Two claims, kept apart:**
- **Replay idempotency** holds for this run and this state: the stored decision wins.
- **Fresh-state determinism** holds for the local test: same events plus same pins give the same decisions
  (`run_tests.py` 3/3, whose golden set includes `R-STALE`, so per-PNR ordering is covered there).

**Offline self-checks:** line parsing, the original-vs-replay regexes, dedupe with conflict detection, sort order, the
send-parameter builder (ID lengths, the correlation ID pattern), the canonical fingerprint. Fed a fixture of archive
lines that includes a replay row and a re-archived retry row.


### 3.4 Bonus: beyond the brief (B5 audit, B6 drills)

LABS asks for the flow, the queries and the replay. Two additions use nothing new (no service, no stack, no Lambda,
no Bedrock call), and each answers a question a reviewer asks but the labs leave open.

**B5 `audit.py --run <run>`: was each decision right, and not only kept?** The replay proves that the stored decision
survives. It does not prove that the decision was correct. Every decision record carries pins (`rules_sha256`,
`ref_data_sha256`), and the decider's own docstring says why: "so a replay (Module 10) can prove it would decide the same
way" (`day8/src/decider/ref_data.py:3-4`). `audit.py` does exactly that:
- reads the archived event (`archive/`) and the terminal record (`decisions/`);
- checks the pins against the local reference files by hash;
- runs the same pure `decide()` on a fresh ticket;
- for a scored APPROVE, maps the recorded score through `risk.recommend` and `risk.apply`, because the model is not
  re-called;
- compares decision, rule and amount.

Result per event: MATCH, MISMATCH, PIN_DRIFT, NO_RECORD or NOT_FRESH. Healthy: 6/6 MATCH. It reads S3 only. This is the
determinism claim (reference §9) carried from the golden set to real cloud records: an independent second computation
of the money.

**B6 `drill.py`: do the safety nets actually catch something?** A detector that has never fired is unproven, so run
both drills after the replay verdict:

| Drill | What we send (through the API, the front door) | What must happen | Proves (readiness row) |
|---|---|---|---|
| `--conflict` | one event of the run again, same `event_id`, `cancellation_timestamp` +1 s (a sender "correcting" without a new ID); never the high-value PNR | decider `refund.conflict`; record `<eid>-conflict-<sha8>` MANUAL_REVIEW R-CONFLICT 0.00 to the review inbox; IDEM and TICKETS unchanged; 11 OK with conflicts 1; 12 still 0 rows; 15 one H3_CONFLICT row; audit still 6/6 | 2 idempotency, 4 money, 5 reconciliation, 11 HITL H3 |
| `--poison` | a valid event for ticket `098-0000000000`, in no booking record | `BookingNotFound` (retryable), `event.retrying` x4, `event.dead_lettering` on attempt 5 (maxReceiveCount 5, visibility 180 s: about 12-15 min); DLQ 1; alarm `accelya-m8-<id>-dlq-not-empty` to `$OPS`; peek by correlation ID (O1); disposition: delete that ONE verified message (queues.sh's own rule) | 7 failure paths, 8 observability ("the 3 a.m. alarm") |

**Isolation.** Drill correlation IDs are `<run>-dr<k>-<PNR>` and `<run>-dl<k>-<PNR>`. They match neither the original
nor the replay pattern, so `original_rows` and `replay_rows` do not move. The poison event ID `drl-<run>-<k>` is outside
the SQL's run scope, and its PNR is its own FIFO group, so it holds back nothing. Order matters: the replay's G1 gate
needs an empty DLQ, so drills always come after the replay verdict.

**Considered and not done** (each is a deliberate choice, not an oversight):
- **A synthetic BSP remittance file matched against 13** (closes scope gap 2 on paper). It would be circular: we would
  invent the counterparty's file from our own projection, so a match proves nothing. It stays in the backlog with a real
  source.
- **An evidence generator script.** The run sheet tees every command into `day10/runs/evidence/` instead: no code to
  review.
- **A Bedrock-written walkthrough.** Budget: about 50 calls for the whole course, mostly spent. It adds no evidence.
- **A dashboard, X-Ray or Step Functions.** Already rejected in section 4, for the reasons given there.

---

## 4. Stack decisions (the council)

**How it was decided.** Each analyst gave every option its strongest honest case first, then its weaknesses, then
scored it 1-5 on seven criteria: money (never refund twice, Decimal, one decision per event), ordering (per PNR),
sandbox (limits, my IAM, what the estate already has), lab time, trace (CloudWatch alone, one prefix), cost, and the
path to production. Maximum 35. "Backlog" means right for production later, wrong for this lab. The critic then
checked every claim against the files.

### 4.1 The 9 reused components: why this stack, and why not the alternatives

| # | Stack | Why | Rejected alternatives (source) |
|---|---|---|---|
| R2 | Lambda per file | Files of 40-2,000 rows validate in under 5 s, triggered per file, pure Python (Day 5 selection facts, `day5/design/m5-selection.template.md`) | Fargate: a cold task per file for 5 s of work; Glue: Spark for 2,000 rows |
| R3 | ECS Fargate job | Nightly, 1-10 min, needs pyarrow (native, about 100 MB) (same source) | Lambda: fits today as an image, but the 15-min limit caps growth; Glue: distributed engine for a one-machine job |
| R4 | API Gateway direct SQS integration -> SQS FIFO | Per-PNR order from `MessageGroupId`; no code on the ingest hop (ref §6 hops 1-2) | an ingest Lambda (extra hop, no value); SQS Standard or an EventBridge bus (no per-PNR order); Kinesis (order per shard, not per PNR; per-shard-hour cost) (ref §10) |
| R5 | Lambda + DynamoDB idempotency and ticket-state | One small decision step; a conditional put makes "decided once" atomic (ref §6 hop 5) | Aurora (cost floor or cold resume, VPC, connections; ordering comes from FIFO, not a database); Step Functions (non-goal: one decision step); recomputing on retry (not deterministic) (ref §10) |
| R6 | SageMaker Serverless | Pays per call, no idle instance; the 1 s + 2 s timeout plus `R-NOMODEL` keeps the decider working when the model is cold (ref §6 hop 5, Day 8) | an always-on endpoint (pays while idle) |
| R7 | Firehose -> S3, SNS | Batches, compresses and partitions; the archive is written before any logic (ref §6 hops 5a, 6-7) | one S3 PutObject per event (many tiny files, slow Athena) (ref §10) |
| R8 | Glue tables with partition projection + Athena | No crawler, no database to run, pay per scan, 100 MB cut-off (`day10/template.yaml`) | Aurora (nothing needs a running SQL server) |
| R9 | Logging contract, correlation IDs, Insights | One prefix finds every hop (Day 1-2, 9) | X-Ray (follows one invocation, not one PNR; see S5) |

R1 (bookings.json) is reference data, not a stack choice.

### 4.2 S1 Orchestration of the flow (B1): **Python + boto3 script on my laptop**

| Option | Score | Verdict | Deciding reason |
|---|---|---|---|
| **(a) Python script on the laptop, reusing `traffic.py`** | **32** | **chosen** | Zero new infrastructure, still 2 Lambdas of 10. 3 of its 6 steps already exist and have run (`traffic.py`). The pre-check imports the same validator m4 runs. Every downstream hop gets the run prefix, so `insights.py trace` needs no change. |
| (d) Fargate task running the same script | 26 | backlog | The production home for the same code: no laptop dependency. Needs an ECR repo, task definition, 2 roles and an image build first: 20+ min on a fresh sandbox. The API key would show in the task's env. |
| (e) Bash with the AWS CLI | 25 | rejected | The pre-check needs Python anyway (two languages). No `jq` on this machine; building JSON in shell risks a numeric `fare_amount` or a new timestamp on re-run (`R-CONFLICT`). |
| (c) One orchestrator Lambda | 21 | rejected | A 3rd Lambda that mostly waits; new stack, role and packaging; a failed async invoke re-runs the whole flow twice. |
| (b) Step Functions | 18 | rejected | A named non-goal (ref §1, §10). Still needs a Lambda for the CSV check. Not buildable in 45 min. |
| (f) Event-driven chain (S3 events, EventBridge) | 16 | backlog (4 -> 5 seam only) | Changes the given m4 template, which `deploy_estate.sh` overwrites. Nothing holds the run as one unit. |

**What (a) costs me:** a laptop process can die mid-flow. That is why the state file and the verify-then-skip resume
(3.1) are mandatory, not optional. The orchestrator's own steps leave no CloudWatch line; they show through the m4, m5
and m8 lines it causes, and its stdout goes into the trace note.

### 4.3 S2 The 4 -> 5 wiring: **manifest gate, then one server-side copy to the same key**

| Option | Score | Verdict | Deciding reason |
|---|---|---|---|
| **(a) Flow script: manifest gate, then CopyObject** | **31** | **chosen** | The only option whose gate reads the manifest. m4 writes the manifest last (`service.py:165` before `:175`), so a manifest with my sha256 means the zone is complete. Changes no template and no given code; needs no new role. |
| (c) EventBridge on the manifest + a copier Lambda | 25 | backlog | The production increment (event-driven, same gate function). Needs a bucket setting in a template `deploy_estate.sh` overwrites, a new Lambda, PassRole. |
| (d) Point m5 at the m4 bucket | 23 | rejected | `BUCKET` is both input and output in `enrich.py`: curated would land in `$B4`, where the m10 table does not look. The task role allows only `$B5`. |
| (f) m4 also writes to `$B5` | 22 | rejected | Changes reviewed m4 code; writes before the manifest says the file is good; couples m4 to its consumer. |
| (e) S3 Batch Operations | 19 | rejected | A job, a role and a report for one 6-row object. |
| (b) S3 Same-Region Replication | 17 | rejected | No gate: validated/ is written before the manifest, so partial files replicate, and enrich curates all of validated/. Needs versioning on both buckets. |

### 4.4 S3 Reconciliation and settlement engine (B2, B3): **Athena SQL files run by `athena10.py`**

| Option | Score | Verdict | Deciding reason |
|---|---|---|---|
| **(a) Athena SQL over the given m10 tables** | **30** | **chosen** | Everything is given (tables, projection, workgroup, runner) and LABS prescribes it. It reads the Firehose copies, so it sees what DynamoDB hides by design: duplicates, overlaps, `R-CONFLICT` records, decisions with no archived event. |
| (b) Views or named queries in the m10 template | 26 | backlog | Production home for H1/H2 queries (ref §5a). Changes the fixed template; a named query cannot take `{run}`. |
| (e) CTAS result tables | 25 | backlog | A daily settlement snapshot for finance audit. Leaves tables and objects that `cleanup_day10.sh` does not delete. |
| (c) Python reading S3 directly | 21 | rejected | Re-implements joins, dedup and partition walking by hand: more ways to miscount money. Ignores the Lab 2 contract. |
| (d) DynamoDB scans | 19 | rejected | A unique key cannot show OVERLAP or EXTRA; `R-CONFLICT` is never committed; no fare in either table; items expire after 90 days. |

**What (a) costs me:** it detects, it does not prevent, and it is about 2 minutes behind (Firehose 60 s). That is
fine: prevention is the decider's job (5b and the conditional put); reconciliation is the independent check.

### 4.5 S4 Replay (B4): **Python script on my laptop, reading the S3 archive**

| Option | Score | Verdict | Deciding reason |
|---|---|---|---|
| **(a) Laptop script: read S3 `archive/`, send to `$Q`** | **32** | **chosen** | Meets every line of Lab 3 (archive source, `$Q` target, new dedup ID, filterable correlation ID) with zero new infrastructure. Money safety does not depend on the mechanism: it comes from decider step 5b and the conditional put. |
| (f) Select the events through Athena instead of S3 | 30 | backlog | Would share the selection logic with reconciliation. Adds a query hop, and whether the body survives the JSON SerDe unchanged is unverified. LABS names S3. |
| (b) Reference hop-10 Fargate job | 27 | backlog | The production design (scoped task role, no laptop). No ECR repo, task or roles exist for it: not buildable in 20 min. |
| (c) Lambda | 27 | rejected | Spends a Lambda on a job the reference gives to Fargate; the time limit forces chunking, which risks per-PNR order in a big recovery window. |
| (e) Re-POST through API Gateway | 26 | rejected | The mapping fixes `MessageDeduplicationId = event_id` (`day8/template.yaml:427`): a new dedup ID is impossible, and inside 5 minutes SQS drops the message while the API still says 200. A silent false proof. |
| (d) SQS DLQ redrive | 24 | rejected | Moves only what is in the DLQ now (nothing, in a healthy run); cannot read the archive or set a new ID. It is the H4 tool, not a replay. |

### 4.6 S5 Proof of "nothing changed" and the tracing scheme: **per-key fingerprints with gates; `<run>-rp<k>-<PNR>`; batch side stays file-level**

| Option | Score | Verdict | Deciding reason |
|---|---|---|---|
| **Fingerprint by known keys + log and queue gates** | **30** | **chosen** | The claim is "the skip path writes nothing", so the test is byte equality of every item the replay could touch: IDEM, TICKETS and the decisions listing. The log outcomes are the independent witness. |
| Consistent full-table Scan | 27 | rejected | Same answer in the lab; in production (about 180k items, live traffic) it always says CHANGED. |
| Athena before/after on decisions | 25 | backlog | Cannot see IDEM or TICKETS; needs a flush before each snapshot. Good as the production check on decisions. |
| Counts | 23 | rejected | Cannot see in-place writes: a ticket update or an `emitted` flip changes no count (`store.py:60-65,78-80`). |
| Two PITR exports, diffed | 22 | rejected | Minutes per export, twice, inside 20 min, for 12 items. PITR is the restore path. |
| **Tracing:** `<run>-rp<k>-<PNR>` for replays | - | **chosen** | Filterable on its own and under the run prefix (3.0). |
| Tracing: replay reuses or suffixes the original ID | 24 | rejected | Mixes replay lines into the original PNR trace; the skips cannot be counted apart. |
| Tracing: a log line per row in m4 | 22 | backlog | Per-PNR batch trace in CloudWatch; changes reviewed m4 code. The link already exists as data: `curated_tickets.source_key/source_line`. |
| Tracing: X-Ray | 18 | backlog | Not deployed; follows one invocation, not one PNR; S3 events and Firehose break the chain. |
| Tracing: a correlation ID per CSV row | 17 | rejected | Breaks the 9-column Module 4 contract and "one upload, one ID". |

### 4.7 Design decisions D1-D11

D1-D7 are from the first draft; the council changed four of them (marked). D8-D11 are new.

| # | Decision | Chosen | Reason (fact) |
|---|---|---|---|
| D1 | Which 6 bookings | **changed:** 1 high-value (refund >= 50,000.00 under its family rule, any family), 1 SAVER and 4 others below the threshold; used tickets **and their PNRs** excluded; frozen in the state file | The draft said "class J, fare >= 55,000". The rule is the refund amount (`decide.py:62-64`). BUSINESS C and D are 100 % too (5 of the 14 high-value tickets), so J alone was too narrow; FLEX could qualify by rule, but no AI FLEX fare reaches 50,000 (highest 14,972.99). The draft's "seeded, so a re-run picks the same six" was false: the used-ticket exclusion changes the free set after the first send. Candidates (journey >= 13-Dec), after excluding the 16 tickets in `day9/runs/.sent` and their PNRs: 12 high-value, 100 below the threshold (42 SAVER); gross 14/107/44. |
| D2 | Cancellation time | **changed:** UTC now, **taken once and frozen** | A new timestamp on a resend changes `payload_sha256`: `R-CONFLICT`. |
| D3 | Passenger name and email | leave them out | Not required by the schema (v1 required list). Step 5a would store them verbatim in `archive/` (`archive.py:15-20`), and AGENTS.md forbids names and emails in logs. |
| D4 | Reconciliation truth set | **changed:** the run's curated tickets and their expected event IDs, plus original archive rows, plus decisions scoped by ID or ticket | The draft's `correlation_id LIKE '{run}-%'` would miss never-received events, mix in replays, catch `-0010` runs and drop conflicts that carry another sender's ID. The state file's HTTP codes become replay gate G0. |
| D5 | Replay source | S3 `archive/` directly | What LABS asks; no extra query hop. |
| D6 | State fingerprint | **changed:** per-key sha256 of IDEM and TICKETS items plus the `decisions/` and `firehose-errors/decisions/` listing, with gates G0-G4, "after" 90 s after the last outcome | Without the gates and the wait, a conflict record still in the Firehose buffer would give a false UNCHANGED. |
| D7 | Where the flow and replay run | laptop now, Fargate in the backlog | No ECR repo or task exists for them; the lab asks for scripts. |
| D8 | Run state | one file `day10/runs/<run>.json`, resume only on the same UTC day | The analysts had three different files; LABS fixes `issue_date = today`. |
| D9 | Warm gate | round 2 all succeed in under 2000 ms | A slow success still fails the decider's 2 s read timeout, and a decision is final per event_id: a cold `R-NOMODEL` cannot be redone without a new run. |
| D10 | Failed POST | retry the same bytes on network error, 429, 5xx; stop on 400 and 403 | The draft said "not retried blindly". Same bytes are safe (FIFO dedup, then 5b), and 429 is real (usage plan). |
| D11 | Lab 1 evidence timing | capture the trace right after Lab 1 | `insights.py trace N` looks back only N minutes (`insights.py:42`); by Lab 3 the m4 and m5 lines are older than 30 min. (Ascending sort with `limit 100` keeps the earliest lines, so replays cannot displace them.) |

### 4.8 Open: five choices for me

Each has a proposal. None needs new code.

| # | Question | Proposal | Alternative |
|---|---|---|---|
| O1 | R3 says "match by ID, not by count", but `queues.sh` shows DLQ counts only. How do I explain a MISSING event by ID? | Only if 11 shows MISSING: a read-only peek (hop 20b), `aws sqs receive-message --queue-url $DLQ --visibility-timeout 0 --max-number-of-messages 10 --message-attribute-names correlation_id --query 'Messages[].MessageAttributes.correlation_id.StringValue'`, repeated until nothing new. The correlation ID names the PNR, so the event ID. Nothing deleted, no body printed; it does raise each message's receive count. | State the gap in the trace note. |
| O2 | How does R2 show the 4 -> 5 copy from CloudWatch alone? `trace.query` does not project `key`, and enrich reads every file under `<run>-job`. | One `aws logs start-query` (hop 22a) over LG4 and LG5 with `filter correlation_id like '<run>' and key like '<file>'`: m4 `zone.written` and m5 `file.read` with the same key. Pasted into the trace note. | Call it a thin spot; prove it with the `$B5` sha256 check printed by the flow. |
| O3 | Per-PNR ordering (readiness row 3): one event per PNR never tests it. | Point to the determinism test: its golden set includes `R-STALE` (`day10/tests/golden/expected.json`). No second event per PNR. | Add a second, older event on one PNR (expect `R-STALE`). Changes the R3 expected set. |
| O4 | HITL evidence (readiness row 11): did the high-value review reach a person? | `python3 day8/scripts/inbox.py $INBOX` once after Lab 2. Note: it deletes what it prints. | Show only the SNS publish in the logs. |
| O5 | Cost at 2,000 cancellations a day | No figures in the design: every number the analysts gave was an unverified list price. Measure with `day9/scripts/cost_check.py` in the sandbox run and put it in the walkthrough. | Estimate from list prices now. |

---

## 4b. Six service-boundary answers for every new hop

Resources are named by their environment variables; IAM is the minimum for my sandbox user, on those ARNs only.

| # | Push/pull | Sync/async | Payload (owner) | Who may do it (minimum) | Failure path | Correlation ID |
|---|---|---|---|---|---|---|
| 1 `bookings.json` -> flow | pull | sync, local file read | booking records: pnr, fare_class, fare_amount (string), journey_date (decider ref data, Day 7-8). `agency_iata` is not in it: one synthetic 8-digit code from the Day 3 sample, frozen in the state file | local file; no IAM | missing file or fewer eligible bookings than the mix: exit 10, nothing sent | none; the run ID seeds the pick |
| 1a flow -> `$TICKETS` Scan | pull | sync, paginated Scan, `ticket_number` only (`traffic.py` `used_tickets`) | ticket keys (decider `store.py`) | `dynamodb:Scan` on the ticket-state table | error: exit 1 before anything is written; on a resume this hop is skipped (pick comes from the state file) | none |
| 2 flow -> `$B4/raw/` | push | sync put; processing async (S3 event, 2 retries, then DLQ4) | the 6-row CSV, 9 Module 4 columns (Day 3-4 rules, pinned by `rules_sha256` in the manifest) | `s3:PutObject` on `$B4/raw/*` | put error: exit 11. Same bytes again: m4 logs `file.already_processed`, a no-op. Processor failure shows as a manifest timeout | metadata `correlation-id=<run>-batch`, adopted by the m4 handler and written into the manifest and the validated/ metadata |
| 5 flow -> `$B4/manifests/` | pull | GetObject every 5 s, up to 420 s | m4 manifest JSON: source_sha256, file_route, rows_in, validated, flagged, duplicates, quarantined, balanced, correlation_id (m4 `service.py`) | `s3:GetObject` on `$B4/manifests/*`; `s3:ListBucket` on `$B4` with prefix `manifests/` (else a missing key is 403, not 404) | 404: keep polling; other sha256: an old file, keep polling; timeout or gate failure: exit 11, nothing copied or sent | manifest `correlation_id` must be `<run>-batch` (else a warning) |
| 6 `$B4` -> `$B5` copy | push | sync server-side copy, then a read-back | the validated CSV byte for byte, header plus `flags`, `source_line` (m4 owns it; m5 reads columns by name) | `s3:GetObject` on `$B4/validated/*`; `s3:GetObject`, `s3:PutObject` on `$B5/validated/*`; `s3:ListBucket` on `$B5` with prefix `validated/` | same sha256 already there: skip; different file there: exit 12, never overwrite; sha256 or metadata mismatch after: exit 12. Nothing started yet, so a re-run is safe | metadata `correlation-id=<run>-batch` travels with the copy; m5 then logs `file.read` with the key under `<run>-job` (O2) |
| 7 flow -> ECS run-task, wait | push to start, pull to wait | async; waiter 10 s x 48 | container override `CORRELATION_ID`; output: exit code 0/2/3/4/1 (`enrich.py`) | `ecs:RunTask` on the enrich task definition (condition: the m5 cluster); `ecs:DescribeTasks` on m5 tasks; `iam:PassRole` on the m5 exec and task roles (condition `iam:PassedToService = ecs-tasks.amazonaws.com`) | `traffic.container` returning `run-task failed: ...`, or exit != 0: exit 13 with the code's meaning and `stoppedReason`; no warm, no POST. A re-run rebuilds everything: idempotent. No ops alert on Day 10 (m9 not deployed), so this check is the alarm | env `<run>-job` on every enrich line and in the curated manifest |
| 7a flow -> `$B5` curated manifest | pull | sync GetObject | `manifests/curated/ticket_issue.manifest.json`: correlation_id, balanced, inputs, partitions (m5) | `s3:GetObject` on `$B5/manifests/curated/*`; `s3:ListBucket` on `$B5` with prefix `manifests/curated/` (else a missing manifest is 403, not 404) | 404 on a resume: the job has not run yet, run it; wrong ID, unbalanced, or no partition for my settlement date: exit 13 | must be `<run>-job` |
| 9 flow -> SageMaker warm | push | sync, 60 s read timeout, 1 attempt per call, 2 rounds of 5 in parallel | the model's 4 features only (`invoke_model.py`, model card) | `sagemaker:InvokeEndpoint` on the m8 risk endpoint | a round-2 failure or a call >= 2000 ms: wait 20 s, warm once more, then exit 14 before any POST | none: the endpoint takes none; latencies go into the state file, and the decider's later `inference.scored` lines carry `<run>-<PNR>` |
| 10 flow -> `POST /cancellations` | push | sync: 200 `queued` or 500; 15 s timeout; 20 rps, burst 40 | cancellation-event v1 as `application/json`, no passenger name or email (Day 6 schema; minor versions only add optional fields) | API key (`x-api-key`) through the usage plan; no IAM. Production: `execute-api:Invoke` with SigV4 | network error, 429, 5xx: same bytes, 3 attempts, then exit 16 (resumable); any other 4xx: exit 15. After a 200 the queue owns failures: 5 receives, then the DLQ | header `X-Correlation-Id: <run>-<PNR>` -> SQS attribute -> decider lines, archive row, decision record |
| 18 me -> Athena | push (StartQueryExecution), then poll | async query, waited on; the client has no timeout; 100 MB cut-off | one SQL statement with `{run}` replaced; result rows as strings, money stays DECIMAL inside the engine | `athena:StartQueryExecution`, `GetQueryExecution`, `GetQueryResults` on the m10 workgroup; `glue:GetDatabase`, `glue:GetTable` on the m10 database and its 3 tables; `s3:ListBucket` on `$B` (condition `s3:prefix` `archive/*`, `decisions/*`, `athena-results/m10/*`) and on `$B5` (`curated/ticket_issue/*`); `s3:GetObject` on those object paths; `s3:PutObject` on `$B/athena-results/m10/*`. Unverified: whether Glue also needs the catalog ARN and Athena `s3:GetBucketLocation`; confirm with a deny test | FAILED: `athena10.py` exits 1 with the reason; over 100 MB: cancelled, tighten partitions; a malformed line: guard column; MISSING within 2 min of the run: buffering, re-run | `{run}` in the SQL; every row carries an event ID or `source_key`; the QueryExecutionId goes in the trace note. No log line per query: a known gap |
| 19 replay -> `$B/archive/` | pull | sync List and Get | GZIP JSON lines: message_id, correlation_id, sent_timestamp, message_group_id, body (decider `archive.py`, no version field: `replay.py` must change with it) | `s3:ListBucket` on `$B` with prefix `archive/`; `s3:GetObject` on `$B/archive/*` | S3 error: exit 1; bad line: exit 3; event set differs from the state file: wait 90 s, once, then exit 3; two bodies for one event: exit 3 | rows selected by the original regex; mints `<replay_id>-<PNR>` for hop 20 |
| 20 replay -> `$Q` send | push | sync SendMessage; processing async | the archived body unchanged; group = PNR; dedup `rp-<replay_id>-<event_id>`; attribute `correlation_id` | `sqs:SendMessage` on the events queue. No queue policy limits senders today; backlog: allow only the API role and the replay role (ref §6 hop 2) | send error: stop, print the count sent, exit 1. Same replay ID within 5 min: SQS drops it; later the decider skips it: both safe | `<replay_id>-<PNR>`, read by the decider (`handler.py:79-84`) onto every line and the archive row |
| 20a replay -> queue depth | pull | sync GetQueueAttributes | ApproximateNumberOfMessages and NotVisible (as `queues.sh`) | `sqs:GetQueueAttributes` on the events queue and the DLQ | non-zero before: exit 3; non-zero after: keep waiting, then INCOMPLETE | none: counts, printed with the replay ID |
| 20b me -> `$DLQ` peek (O1, only on MISSING) | pull | sync ReceiveMessage, visibility 0, up to 10 per call | correlation ID attribute only; no body printed | `sqs:ReceiveMessage` on the m8 DLQ | nothing deleted; raises each message's receive count (the DLQ has no redrive of its own) | the attribute is the correlation ID, which names the PNR |
| 21 replay -> IDEM, TICKETS, `decisions/` | pull | sync GetItem (ConsistentRead) per key; List and Get on `decisions/` | items (decider `store.py`) and the listing: hashed only, never printed or saved | `dynamodb:GetItem` on the idempotency and ticket-state tables; `s3:ListBucket` on `$B` with prefixes `decisions/`, `firehose-errors/decisions/`; `s3:GetObject` on `$B/decisions/*` | gate failure before: exit 3, nothing sent; error after: INCOMPLETE, never UNCHANGED; digest differs: CHANGED, exit 4 | none on the call; snapshot files named by the replay ID |
| 21a replay -> Logs Insights | pull | StartQuery, polled every 20 s, up to 8 min (Insights lags 1-2 min) | the outcome query in 3.3 step 5; result: event IDs and message names only | `logs:StartQuery` on the decider log group; `logs:GetQueryResults` (whether it takes a resource ARN is unverified: a backlog IAM review item for the Fargate role) | query failed: retry once; fewer outcomes than events at 8 min: INCOMPLETE, run `queues.sh` | the filter is the replay ID itself |
| 22a me -> Insights over LG4 + LG5 (O2) | pull | StartQuery, then GetQueryResults | `fields @timestamp, @log, message, correlation_id, key \| filter correlation_id like '<run>' and key like '<file>'` | `logs:StartQuery` on the m4 and m5 log groups; `logs:GetQueryResults` | no rows within 2 min: Insights lag, run again; still none: the copy hop is a thin spot, use the flow's sha256 line | the filter is the run prefix; m4 `zone.written` under `<run>-batch`, m5 `file.read` under `<run>-job` |
| 24 scripts <-> local run files | push and pull | sync file reads and writes | `day10/runs/<run>.json` and the replay files (IDs, codes, hashes; the event bodies only in the run file, never printed); the CSV; `day9/runs/.sent` (ticket numbers, read for exclusion, appended at step 7) | my local user; `day10/runs/` is gitignored | write error: stop before the next AWS step; a lock that exists: exit 2 | the file names carry the run or replay ID |

---

## 5. Sequence

**Now, without a sandbox (local, free):**
1. I review and approve this design (sections 3, 4, 4b; the five choices in 4.8).
2. Write `capstone_flow.py`, `replay.py` and the 5 SQL files, each pure function with an offline self-check.
3. Write the take-home `day10/takehome/readiness-rohitb.md`.
4. Optional: the missing Lab 5 neighbour reviews for Days 6-9 (section 7), using classmates' pushed branches.

**With the sandbox:** superseded by the step-by-step run sheet `day10/design/m10-runbook-sonnet.md` (about 2 h of a
3 h sandbox; adds the SQL smoke test, the audit and the drills). The table below is the original outline.

**Original outline (about 1 h 40 min):**

| Order | Step | Time |
|---|---|---|
| 1 | Keys, `sts`, then `deploy_estate.sh rohitb` (start it first: about 13 min) | 15 min |
| 2 | During the deploy: `day10/tests/run_tests.py` 3/3 and `day8/tests/run_tests.py` (golden 24/24, 23/23: readiness row 1); m10 stack deploy; `source day10/scripts/env.sh rohitb` | - |
| 3 | `capstone_flow.py --run rohitb-d10-001` | 6 min |
| 4 | Trace (wait 2 min for Insights): **capture the Lab 1 evidence now** (D11). Trace one **APPROVE** PNR for the template's `refund.decided` and `inference.scored` rows, and add the high-value PNR's `refund.decided` line as the MANUAL_REVIEW to follow (`R-HIGHVALUE` never reaches the model, so it has no `inference.scored`). The copy-hop query (O2); section 1 of the trace note | 10 min |
| 5 | Queries 11-15 (wait 2 min for Firehose); `inbox.py $INBOX` (O4); section 2 | 15 min |
| 6 | `replay.py` (gates, send, up to 8 min of waiting, 90 s settle); query 11 again; section 3 | 15 min |
| 7 | Optional, same estate: Day 9 Lab 4 (IAM fix plus `cost_check.py`, which also answers O5), Day 8 Lab 5 (the 1 ms fallback, then restore 2000 ms) | 25 min |
| 8 | Walkthrough and backlog files. `git add day10/capstone day10/design day10/reviews` only (the deploy left modified given copies in day4/, day5/, day8/); commit; `cleanup_day10.sh`; `git checkout -- day4 day5 day8`; `git status` clean. Readiness row 7 (poison to DLQ with a trail): cite the earlier DLQ evidence or list it as a gap | 10 min |

---

## 6. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| `bookings.json` journeys end on **2026-12-28** | After excluding used tickets, high-value candidates drop from 12 (journey >= 13-Dec) to 3 (>= 23-Dec) and 0 (>= 26-Dec) | Run the capstone before about 21-Dec (journeys from 23-Dec still give 3). The flow stops with exit 10 instead of sending departed tickets. |
| Cold endpoint | 9-Dec evidence: a cold wave was 8/8 `R-NOMODEL`; a decision is final per event | Warm gate D9, right before the POSTs |
| A laptop flow can die mid-run | Half-done run | State file plus verify-then-skip resume, same UTC day |
| A run that crosses UTC midnight | Business date and `issue_date = today` no longer agree | Resume refused (exit 2); new run ID |
| `enrich` rebuilds curated from **all** of m5 `validated/` | Old lab files are curated too | Queries scope by `source_key` regex |
| Firehose buffers 60 s; Insights lags 1-2 min | Too-early checks show MISSING or a false CHANGED | Wait 2 min before Lab 2; replay gate G3 and the 90 s settle |
| The risk model may route an extra ticket to review | More OPEN_REVIEW rows than planned | Correct behaviour; queries show it |
| Every MANUAL_REVIEW stays open (`R-REVIEWED` cannot happen here) | The `projected_net` never includes review refunds | Shown as open review amount; backlog: a corrections route |
| No queue policy on `$Q` | Anyone with `sqs:SendMessage` can bypass the API | Backlog item (ref §6 hop 2) |
| `logs:GetQueryResults` resource scoping unverified | A future Fargate replay role might need `*` | Backlog IAM review |
| PyYAML is not installed (pip blocked until a pypi repo is bound) | The Day 9 checker needs it; Day 10's test does not | Use SAM CLI's Python for the Day 9 checker |
| New sandbox, parallel `sam deploy` race on the SAM bootstrap stack (seen 04-Dec) | m4 or m8 fails on the first run | Re-run `deploy_estate.sh` once the bootstrap stack is CREATE_COMPLETE |

---

## 7. Days 1-9: what is complete, what is not

| Day | Branch on the remote | Missing |
|---|---|---|
| 1-5 | pushed, up to date | - |
| 6 | pushed, up to date | Lab 4 evidence (minor version, DLQ, redrive) is not on the branch; Lab 5 neighbour review (`day6/reviews/`) |
| 7 | pushed, up to date | Lab 5 neighbour review (`day7/reviews/`) |
| 8 | pushed, up to date | Lab 5: the 1 ms fallback run (AWS) and the neighbour review |
| 9 | pushed, up to date (Labs 1-2) | Lab 3 incident (needs the trainer's code), Lab 4 IAM fix plus cost review (AWS), Lab 5 review |

Checked on 11-Dec from the local refs: days 6-9 are 0 commits ahead of and 0 behind their origin branches, so
they were pushed on 10-Dec. Only `day10-rohitb` is still local. Pushing is blocked for the assistant by organisation
policy; I push it myself when it has commits.

---

## Appendix: what the critic corrected

These were wrong in the analyses or the first draft. The design above uses the corrected versions.

- The validator call: `load_rules` returns 3 values and `load_ref` 2, so `classify(..., *load_rules(p), load_ref(r))`
  would raise a TypeError (`validator.py:60,71,129`). Fixed in 3.1 step 2.
- `invoke_model.py --warm` returns 0 even when every call fails (`invoke_model.py:45-51`). Fixed by D9.
- High-value is decided by the refund amount, not class J (`decide.py:62-64`). Fixed in D1.
- "A re-run picks the same six" was false (used-ticket exclusion). Fixed by freezing the pick (D1, D8).
- The pick excluded used tickets but not their PNRs (`traffic.py:61-63` does both). Fixed in D1.
- Five different replay correlation IDs, dedup IDs, state files, exit codes and waits across the analyses. One set in
  3.0.
- Several file:line citations pointed past the end of a file (`store.py` has 80 lines, `risk.py` 78,
  `archive.py` 36, `logging-contract.json` 65). Citations in this document were re-checked against the files on
  11-Dec.

A second check of this document (3 independent readers: citations, requirements and consistency, money and safety;
42 findings, no blockers) found and this version fixes:
- OVERLAP could never fire: deduping on `decision_id` merges two different decisions for one event. Dedup is now on
  the whole content (3.2 rule 3).
- The expected event set came only from curated tickets, so an event whose ticket never reached curated was out of
  scope. Now a union with the archive and the decisions (3.2 rule 1, status NO_ISSUE).
- `bookings.json` has no `agency_iata`, which rule R-09 requires: one synthetic 8-digit code (3.1 step 1).
- The POST lacked `Content-Type: application/json`, the only type the integration maps (3.1 step 7).
- No exit code for exhausted retries: exit 16 (3.0).
- The m4 manifest wait (300 s) ignored Lambda's waits between async retries: 420 s, resumable.
- Tickets were added to `.sent` before the pre-check, burning scarce high-value tickets on a failed run: now at step 7.
- D11's reason was wrong (the look-back window is the risk, not `limit 100`).
- The firehose-errors prefix puts the error type before the day: the whole prefix is listed.
- Days 6, 7 and 9 were already pushed (section 7).

## Appendix: as built (12-Dec-2026)

Code is in `day10/capstone/`: `capstone_flow.py`, `replay.py`, `sql/11`-`15`, `test_capstone.py` (17 offline checks, all
pass) and `takehome/readiness-rohitb.md`. Determinism 3/3. Nothing has run on AWS or in Athena yet. Differences from
the design above:
- `capstone_flow.py --plan` (new, offline): shows the pick and pre-checks the CSV without AWS or a state file.
- `12_over_refund.sql` keeps "0 rows when healthy", the checklist's own test (row 4). An empty result cannot hide a
  broken scope, because 11 shows the 6 OK rows from the same CTEs, and the guard columns are on every row of 11.
- Every SQL file ends with the two guard columns (`null_archive_lines`, `null_decision_lines`) on each row.
- `replay.py --check` (new): runs gates G0-G4 and sends nothing.
- The SQL is untested against Athena (no sandbox yet): expect to fix syntax on the first run. No SQL parser is installed
  here and none was installed.
- Added B5 `audit.py` and B6 `drill.py` (section 3.4), with self-checks: 21 checks in total, all pass.
- A lecturer-style adversarial review on 13-Dec (1 blocker, 7 important) found, and this version fixes:
  - **The blocker:** Git Bash rewrites `LG=/aws/...` into a Windows path for Python, so the replay would have sent its
    messages and then failed. Fixed two ways: the run sheet exports `MSYS2_ENV_CONV_EXCL`, and `replay.py` refuses
    before sending.
  - **14's `balanced` was always true by algebra:** replaced by `fare_breaks`, the curated fare against the archived
    event fare.
  - **The fingerprint missed writes under other keys:** it now adds whole-table counts.
  - **The run sheet could not see exit codes behind `| tee`:** it now uses `set -o pipefail`.
  - **Outcome rows with no event_id crashed the replay:** handled now.
  - **The "after" fingerprint used a re-computed day window:** it now uses the union with the "before" days.
  - **A dropped HTTP connection raised a traceback:** it now counts as a retried network error.
  - **The defence pack overstated or misstated some answers:** corrected the trace row, the TTL answer, the
    replication reason and the `-0010` example, and added the three hardest trainer questions.
- Defence pack: `day10/design/m10-defence-rohitb.md`. Run sheet for the sandbox: `day10/design/m10-runbook-sonnet.md`.

### As built: sandbox run of 13-Dec-2026 (run `rohitb-d10-001`)
- The flow, queries 11-15, audit, replay (UNCHANGED, 6/6 `refund.duplicate_skipped`), conflict drill and poison drill all ran as designed. The five SQL files needed no syntax fix on Athena. No `.py` file was changed during the run.
- The file and business date are 2026-12-13; the sandbox clock crossed midnight UTC later, which did not matter because nothing was resumed across the day.
- Credentials: `env.sh` forces profile `accelya`, whose token was invalid; the working keys were in profile `pluralsight`, so the shell exported them as environment variables (no config file changed).
- Python 3.12.10 was installed (user scope, winget) because `sam build` for m8 needs a 3.12 binary; the default stayed 3.13.
- `deploy_estate.sh` left m8 at `ModelVersion=none` after a segfault in its events subshell; m8 was deployed a second time by hand with `ModelVersion=refund-risk-v1`.
- The shared SAM managed stack raced when two `sam deploy` commands started together; waiting for `CREATE_COMPLETE` and re-deploying fixed it.
- Not done: stack cleanup (`cleanup_day10.sh`) was left to the user because the sandbox was reset; `git checkout -- day4 day5 day8` was done after the final commit.
