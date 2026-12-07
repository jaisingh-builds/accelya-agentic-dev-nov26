# DAY 10 - Module 10: Capstone
### Topic: One Ticket, Issue to Settlement
**Date:** Fri 4 Dec, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 10 is about:**

This is the final day of the course. You don't build anything new today. Instead, you take everything you built from Days 1–9 and run it as one complete, end-to-end pipeline. Then you prove it works — not by saying "it worked," but by showing actual evidence on screen.

Think of it like a final exam for a pilot: you don't learn new manoeuvres. You take the plane up, complete the full checklist, land safely, and then explain to the examiner exactly what you did and why.

**Three things happen today:**

1. **Run it** — Trigger the full pipeline: a booking creates a ticket, the ticket gets cancelled, a refund decision is made by the AI model, and a projected settlement is calculated. All of this under one "run ID" so every step can be traced.

2. **Prove it** — Using only CloudWatch logs, trace one specific PNR (passenger name record — the booking reference) from start to finish. Then replay the exact same run from the archive and show that nothing changed.

3. **Defend it** — Present for 5 minutes to a group of 4, showing live commands and outputs (not screenshots). Your peers score your work on a 12-row checklist. The trainer then gives feedback.

**Key details:**
- This is **individual work** — your own estate, your own evidence, your own git branch
- Submitted on GitHub (two pushes with specific deadlines)
- A take-home readiness check is due Sunday 6 Dec

---

## Slide 2 - The Capstone Scenario

**What the full flow looks like — from booking to settlement:**

The scenario follows one airline ticket through its entire lifecycle:

1. **Booking** — A passenger books a flight. This creates a PNR (a unique booking reference like `ABC123`). Today this is "seeded" from reference data — meaning the system pretends a booking event arrived, rather than it actually coming from a real booking system. This is intentional (see "Not in Scope" below).

2. **Ticket issue (batch)** — Day 4's Lambda processor picks up the booking and validates it. Six tickets are issued and written to the `validated/` folder in S3 as CSVs.

3. **Cancellation (real time)** — The passenger cancels. The cancellation event goes through the Days 6–8 pipeline: API Gateway → SQS FIFO queue → Lambda decider.

4. **Refund decision** — The Day 8 SageMaker model scores the cancellation and returns either `APPROVE`, `REJECT`, or `MANUAL_REVIEW`.

5. **Projected settlement** — An Athena SQL query calculates: `fare amount − approved refund amount = what the airline is owed`. This is "projected" (estimated based on approved refunds), not matched against an actual bank payment.

6. **Replay** — The exact same run is replayed from the archived S3 events. The state of the system must be identical — no duplicate charges, no changed amounts.

**What "Not in Scope" means — and why you say it upfront:**
- **Booking is seeded** — a real system would have a booking event arrive on a queue from a reservation platform. Today it's pre-loaded test data.
- **Settlement is projected** — a real system would match against actual bank remittances (like the BSP file from Day 5). Today you calculate it from the data you have.

Both of these go into your **backlog** — a list of "what needs to be done before this goes to production." Saying the scope upfront is a professional habit: tell your audience what the system does and what it doesn't, before they ask.

---

## Slide 3 - What's Given vs What You Do

**Everything is pre-wired. Your job is to run it, read it, and prove it.**

**What the repo gives you (tools already built):**

- `deploy_estate.sh` — the same script from Day 9 that deploys all three estate stacks (m4 batch, m5 container, m8 real-time) in parallel
- `capstone_flow.py` — a single script that triggers the ENTIRE pipeline in one command: seeds the booking, triggers the batch, sends cancellation events, and waits for decisions
- `m10 stack` — a SAM deployment that creates Athena tables and 5 SQL queries (numbered 11–15) for checking the books
- `replay.py` — replays a past run from the S3 event archive
- `snapshot.py` — takes a "snapshot" of the system state (queue depths, DLQ counts, decision counts) so you can compare before and after a replay
- Note, review, and backlog templates — structured Markdown files you fill in

**What YOU do:**
1. Run one complete flow on your estate
2. Trace one PNR hop-by-hop using CloudWatch logs
3. Run Athena queries 11–15 to check the books (no over-refunds, every event decided)
4. Replay the run from the S3 archive and prove nothing changed
5. Present, review a peer's capstone, write a backlog

**What is an "S3 archive"?**
When events flow through the system (SQS → Lambda), they are also saved ("archived") to an S3 folder. This is like a recording — if you need to replay what happened, you read from this archive rather than re-triggering live events. This is how you prove idempotency: replay the same events and show the final state is identical.

---

## Slide 4 - Agenda: 4 Hours

| Time | What happens |
|------|-------------|
| 09:30 | Briefing + Setup — branch, deploy estate and capstone stack while listening |
| 09:45 | **R1–R2** — Run the full flow, trace one PNR, write trace note §1 |
| 10:30 | **R3–R5** — Books, settlement, replay, write trace note §2–3. Push 1 by 11:35 |
| 11:35 | Break (10 minutes) |
| 11:45 | **R6** — Prep (10 min), peer review circles (40 min), trainer critique (25 min), backlog (15 min). Push 2 by 13:15 |
| 13:15 | Submit and clean up — delete all stacks, note the take-home brief |

**What is "Push 1" and "Push 2"?**
Two hard deadlines for submitting your evidence to GitHub:
- **Push 1 by 11:35** — your trace note with the PNR trace, books, and replay evidence
- **Push 2 by 13:15** — your walkthrough notes, your peer review, and your backlog

---

## Slide 5 - What "Done" Looks Like

**Six requirements. Each needs actual evidence — not just a claim.**

| # | Requirement | You're done when you can show... | Recorded in |
|---|-------------|--------------------------------|-------------|
| R1 | Run the flow end to end | Six tickets issued in batch, cancelled in real time, each with a refund decision, all under one run ID | — |
| R2 | Trace one PNR | Every single step of one ticket from CloudWatch alone: timestamp, which log group, what message, what correlation_id | trace note §1 |
| R3 | Account for every event | Each event ID in the run was decided exactly once — or explained (DLQ, in-flight). No over-refund. | trace note §1 |
| R4 | Project the settlement | Fare issued − approved refund per ticket and in total. Any open MANUAL_REVIEWs listed. | trace note §2 |
| R5 | Replay safely | Run replayed from S3 archive. State before = state after. | trace note §3 |
| R6 | Defend it | 5-minute walkthrough with live evidence on screen, scored peer review, backlog written | day10/reviews/ |

**What is a "run ID"?**
A unique identifier you assign to this specific run — like `g01-d10-001`. Every log line, every event, and every decision in this run carries this ID as the `correlation_id`. It lets you search across all three systems (batch, container, real-time) and see exactly what happened during this one run.

**What is "accounting for every event"?**
You sent 6 cancellation events. You need to show that all 6 were decided: some approved, some rejected, some in MANUAL_REVIEW — but none missing, none decided twice, and no refund given more than once (over-refund). Athena query 12 checks for over-refunds — it should return 0 rows.

---

## Slide 6 - Setup Before the Briefing Ends

You start the deployments immediately so they run in the background while the briefing continues.

**Step 1 — Activate your environment:**
```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
export AWS_PROFILE=accelya
```
Sets `$L` to your learner ID, activates the Python virtual environment, and points the AWS CLI at your Pluralsight sandbox account.

**Step 2 — Create today's branch:**
```bash
git checkout main && git pull
git checkout -b day10-$L
pip install -q -r requirements.txt
```
Pulls the latest code (including `day10/`) and creates your personal capstone branch. All your submissions go here.

**Expected:** You're on branch `day10-<id>`, with both `day9/` and `day10/` folders present.

**Step 3 — Deploy your estate (runs ~10 minutes in background):**
```bash
bash day9/scripts/deploy_estate.sh $L
```
Same script as Day 9. Deploys your three working stacks (m4 processor, m5 enrich, m8 real-time) in parallel. Takes about 10 minutes — it runs while you listen to the briefing.

**Expected:** `ESTATE READY` — your m4, m5, m8 stacks with the reviewed code.

**Step 4 — Deploy the capstone stack:**
```bash
(cd day10 && sam deploy --template-file template.yaml \
  --stack-name accelya-m10-$L \
  --parameter-overrides LearnerId=$L)
```
**What this creates:**
- Athena Workgroup for running the capstone queries
- Five Athena SQL queries (numbered 11–15) pre-loaded for checking the books:
  - Query 11: all events decided once and only once
  - Query 12: zero over-refunds
  - Query 13: one row per PNR with its fare, refund, and projected settlement
  - Query 14: open MANUAL_REVIEWs that need human action
  - Query 15: summary totals (total fare, total approved refund, net settlement)
- Glue tables pointing at the curated Parquet data from Day 5

**Expected:** `accelya-m10-<id> created (< 1 min)`.

**Step 5 — Load names and run the determinism check:**
```bash
source day10/scripts/env.sh $L
python3 day10/tests/run_tests.py
```
`env.sh` loads all the resource names (cluster ARN, bucket name, queue URL, etc.) into environment variables. `run_tests.py` runs a determinism test — it replays a fixed input three times and checks the output is always identical.

**Expected:** `Day 10: determinism 3/3 → DETERMINISTIC`

**What is "determinism"?**
A system is deterministic if, given the same input, it always produces the same output. For example: the same ticket with the same fare and the same cancellation should always produce the same refund amount — not sometimes different. This is essential before going to production. If the same event produces different outcomes on different runs, the system has a bug.

---

## Slide 7 - How to Submit on GitHub

**Two deadlines, two pushes to your personal branch.**

**What is a "branch" in git?**
Imagine a shared document that many people are editing. A branch is your own private copy where you make changes — without affecting anyone else's copy. When done, the branch is your submission. No "pull request" (request to merge into the shared copy) needed — the branch itself is what the trainer reviews.

---

**Push 1 — by 11:35**

This is your capstone evidence: the trace note with three sections.

```bash
cp day10/design/m10-trace.template.md \
   day10/design/m10-trace-$L.md
# Fill it in, then:
git add day10/design
git commit -m "m10 part A: $L"
git push -u origin day10-$L
```

What `m10-trace-<id>.md` contains:
- **§1 (trace):** The step-by-step PNR trace from CloudWatch. For one specific PNR: every log group that wrote a line, what the message was, and what `correlation_id` it had.
- **§2 (books):** The settlement projection — fare − approved refund per ticket, and the query outputs from queries 11–13.
- **§3 (replay):** Evidence that the replay produced an identical state — same snapshot counts before and after.

The `-u origin day10-$L` part sets the "upstream" — it creates the branch on GitHub the first time you push. Subsequent pushes just use `git push`.

---

**Push 2 — by 13:15**

This is your presentation materials and peer review.

```bash
git add day10/reviews
git commit -m "m10 part B: $L"
git push
```

What goes in `day10/reviews/`:
- `walkthrough-<id>.md` — your 5-minute walkthrough notes
- `review-of-<their-id>.md` — your scored review of a neighbour's capstone
- `backlog-<id>.md` — your list of what needs to happen before this system goes to production

---

**Take-home — by Sunday 6 Dec**

An individual readiness check done in your own time.

```bash
git add day10/takehome
git commit -m "m10 take-home"
git push
```

The brief is in `day10/takehome/README.md`. Done on your own, on your own branch, by Sunday evening.

---

## Slide 8 - R6: The 5-Minute Presentation

**Groups of 4. All groups present at the same time. 5 minutes each, then 4 minutes of peer scoring.**

You show live commands and their output — not screenshots. The idea is to prove it works RIGHT NOW, not "it worked earlier."

**What to show, minute by minute:**

**Minute 0–1 — Your estate and the scope**
Show: `source day10/scripts/env.sh $L` output (proves all stacks are running and all names are loaded) and `python3 day9/scripts/alarms.py` (shows all 7 alarms green — nothing broken).
Say: "I'm using seeded booking data and projected settlement — not a live booking system or actual bank remittances. Both are in my backlog."

**Minute 1–2 — One ticket, issue to projected settlement**
Show: The PNR trace from your trace note (§1). One PNR's journey through CloudWatch — batch log, container log, real-time log, final decision.
Then show: query 13 for that specific PNR — its row showing fare, approved refund, and net settlement.

**Minute 2–3 — Every event ID accounted for**
Show: `python3 day10/scripts/athena10.py day10/sql/11_all_decided.sql` — returns "all OK" (every event decided exactly once).
Show: `python3 day10/scripts/athena10.py day10/sql/12_over_refunds.sql` — returns 0 rows (no event was refunded more than once).

**Minute 3–4 — Replay changes nothing**
Show: `snapshot.py` output — 6 of 6 items UNCHANGED. The system state before and after the replay is identical.
Show: `determinism 3/3` from `run_tests.py`.

**Minute 4–5 — What you'd do before going to production**
Show: your top backlog item (the most important thing that's not done yet — probably "real booking events on a queue" or "matched remittances from BSP").
Mention: one AI output you used but then rejected or verified — this is required by row 12 of the scoring rubric.

---

## Slide 9 - How It's Scored

**12 rows, 0 to 2 points each. Maximum 24 points.**

Scoring:
- **0** = missing (not shown)
- **1** = claimed without evidence, or only partly shown
- **2** = shown with actual evidence on screen

Verdict: **Ready** / **Ready after fixes** / **Not ready**

| Rows | Area | To get a 2, you must show... |
|------|------|------------------------------|
| 1 | Correctness, scope | All tests pass (estate tests 24/24, container 23/23, determinism 3/3). Claims match what's on screen. |
| 2–3 | Idempotency, ordering | Replay produces UNCHANGED state. Events for the same PNR are processed in FIFO order. A "stale" event (old, out-of-order) never moves a ticket forward. |
| 4–5 | Money, reconciliation | All amounts use `decimal` type (no floating-point rounding errors). Zero over-refunds. Every event ID is accounted for. |
| 6–7 | Traceability, failure paths | One PNR traced purely from CloudWatch. DLQ trail visible (what went to the DLQ and why). Fallback paths named (what happens when the model is unavailable). |
| 8 | Observability | All alarms have runbooks in their description. `alarms.py` shows them from your Day 9 branch. |
| 9–10 | Security, cost | IAM roles are scoped (no wildcard permissions). No PII (passenger names, emails, fares) appears in log lines. All stacks deleted by the end. |
| 11–12 | Human review, AI use | MANUAL_REVIEW decisions reach a real human (shown via `inbox.py`). AI prompts were kept, and at least one AI output was rejected or corrected. |

**Row 12 explained — "AI is allowed, but show your judgement":**
During the capstone you used AI assistance (the AI assistant for writing SQL queries, trace notes, etc.). Row 12 asks you to show that you didn't just blindly accept every AI output. You should have at least one example where you read the AI output, spotted a problem, and either corrected it or rejected it entirely. Keep the original prompt and both outputs (the AI's and your corrected version) in your files.

---

## Slide 10 - Ground Rules

**Six rules for the capstone:**

**Rule 1 — Individual work**
Your own estate, your own evidence, your own branch. You can discuss concepts with neighbours, but every command you run is on your personal AWS account, and every line you write in your trace note is your own observation.

**Rule 2 — Evidence, not intentions**
"I think it worked" or "it should have done X" scores 1 at most. Only showing the actual output on screen scores 2. If you can't show it, you haven't proven it.

**Rule 3 — AI is allowed**
You can use AI to write SQL queries, draft your trace note, or help explain concepts. But you must keep the prompts you used and at least one example of an AI output you rejected or corrected. This is Row 12 of the scorecard.

**Rule 4 — Say the scope**
Before anyone asks, say out loud: "Booking is seeded, settlement is projected." Don't wait for someone to ask "where does the booking come from?" Naming your assumptions upfront is professional — it shows you understand the difference between what works and what's production-ready.

**Rule 5 — Synthetic data only**
No real passenger data, no real flight bookings, no real fares from production systems. Everything in the demos must be test data. This is both a legal requirement and a course rule.

**Rule 6 — Clean up**
By 13:15, every stack must be deleted. No AWS resources left running = no ongoing cost on the sandbox account. The left-overs check in `cleanup_day10.sh` must print nothing.

---

## Slide 11 - Close: Before You Leave

**Final checklist before the sandbox closes:**

- Push 1 submitted: `m10-trace-<id>.md` with §1, §2, and §3
- Push 2 submitted: walkthrough, peer review, and backlog
- Cleanup run and left-overs check is empty
- Sandbox ended in Pluralsight (the web panel where you manage your sandbox account)
- Take-home brief noted: `day10/takehome/README.md`, due Sunday 6 Dec

**The cleanup command:**
```bash
export AWS_PROFILE=accelya
bash day10/scripts/cleanup_day10.sh $L
```

What this does:
1. Deletes the m10 capstone stack (`accelya-m10-<id>`) first — it references the other stacks' resources
2. Deletes m4, m5, and m8 in parallel (takes about 4 minutes)
3. Runs a "left-overs check" — if anything is still running, it prints it. The check should print nothing.

```bash
git checkout -- day4 day5 day8   # restore the given reference files
git status                        # should show nothing unpushed
```

The `git checkout -- day4 day5 day8` restores those folders to the original given versions (in case you accidentally modified them during the capstone). `git status` should then show a clean state — nothing uncommitted, nothing unpushed.

---

## Slide 12 - Course Complete

**Day 10: wrapped.**

**You ran it:**
Batch (Day 4), container (Day 5), real time (Days 6–8), and an AI model (Day 8) — all working together as one flow on your own personal AWS estate. No new services built today — just the whole system running as one.

**You proved it:**
One PNR traced from CloudWatch, hop by hop, using only the `correlation_id`. Every event accounted for. A replay that changed nothing. Numbers checked with SQL.

**You defended it:**
Five minutes of live evidence, not slides. A scored peer review. A backlog of what's missing before production.

**What happens next:**
The take-home readiness check (due Sunday 6 Dec) is a final individual assessment covering the full course. It's done on your own, on your own branch.

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Capstone** | The final project that ties together everything learned during the course |
| **PNR** | Passenger Name Record — the unique booking reference (like `ABC123`) that identifies one passenger's booking |
| **Run ID** | A unique identifier you assign to one complete run of the pipeline (e.g., `g01-d10-001`). Every log line and event in that run carries this as `correlation_id`. |
| **Seeded booking** | Pre-loaded test data that pretends a booking event arrived, instead of it coming from a real reservation system |
| **Projected settlement** | An estimated calculation of what's owed (fare − approved refund), rather than matching against actual bank payments |
| **Over-refund** | Refunding the same ticket twice — a serious financial error. Idempotency and the DLQ prevent this. |
| **Idempotency** | Running the same operation twice gives the same result. Replaying the same event should not create a second refund. |
| **Determinism** | The same input always produces the same output — every time, with no randomness |
| **Replay** | Re-running the same events from the S3 archive. Used to prove idempotency and to recover from failures. |
| **Snapshot** | A point-in-time record of system state (queue depths, decision counts) used to compare before and after a replay |
| **S3 archive** | An S3 folder where every event that passed through SQS is also saved — acts as a recording for replay |
| **Athena** | AWS serverless SQL query service. You write a SQL query and it reads directly from S3 Parquet files. |
| **Glue tables** | Metadata definitions in the AWS Glue Catalog that tell Athena how to read the Parquet files in S3 |
| **DLQ trail** | A record of which messages ended up in the Dead Letter Queue and why — proves failure paths were handled |
| **Fallback** | What the system does when something fails (e.g., when the AI model is unavailable → decision becomes `MANUAL_REVIEW`) |
| **Backlog** | A prioritised list of things that need to be done before the system is production-ready |
| **FIFO ordering** | First-In-First-Out — events for the same PNR are processed in the order they arrived |
| **Stale event** | An old, out-of-order event (e.g., a cancellation that arrives after the ticket was already settled). Must be detected and rejected. |
| **MANUAL_REVIEW** | A refund decision that the AI model couldn't make confidently — a human must review it. `inbox.py` shows these. |
| **DECIMAL type** | A precise number type for money. Using `float` can introduce tiny rounding errors (e.g., `10.1 + 0.2 = 10.299999...`). DECIMAL is exact. |
| **PII** | Personally Identifiable Information — passenger names, emails, passport numbers. Must never appear in logs. |
| **Runbook** | A set of instructions in an alarm's description telling on-call what to look at first when the alarm fires |
| **IAM scoped roles** | IAM roles that only allow specific actions on specific resources — no wildcards |
| **Walkthrough** | The 5-minute live presentation where you show your evidence on screen |
| **Peer review** | Scoring a colleague's capstone on the 12-row checklist after their walkthrough |
| **Synthetic data** | Fake test data with no real passenger information — used instead of real production data |
| **git branch** | Your personal copy of the code where you make changes without affecting others. The branch name is your submission. |
| **Push 1 / Push 2** | Two hard deadlines for uploading your evidence to GitHub |
| **Take-home** | The individual readiness assessment done in your own time, due Sunday 6 Dec |
| **`capstone_flow.py`** | A script that triggers the entire pipeline in one command — seeds the booking, runs batch, sends cancellations, waits for decisions |
| **`replay.py`** | Reads events from the S3 archive and re-sends them through the system — used to prove idempotency |
| **`snapshot.py`** | Captures current system state (queue depths, counts) for before/after comparison |
| **`athena10.py`** | A helper script that runs a SQL query file through Athena and prints the result |
| **Query 11** | "Are all event IDs decided exactly once?" — should return "all OK" |
| **Query 12** | "Are there any over-refunds?" — should return 0 rows |
| **Query 13** | One row per PNR: fare amount, approved refund, projected net settlement |
| **Query 14** | Open MANUAL_REVIEWs waiting for a human decision |
| **Query 15** | Totals: total fare issued, total approved refunds, net settlement across all 6 tickets |
| **`alarms.py`** | Lists all 7 CloudWatch alarms and their current state (OK / ALARM) |
| **`cleanup_day10.sh`** | Deletes all four stacks (m10 first, then m4+m5+m8 in parallel) and runs a left-overs check |
| **Left-overs check** | A script that lists any AWS resources still running after cleanup — should print nothing |
| **`deploy_estate.sh`** | From Day 9 — deploys the three estate stacks (m4, m5, m8) in parallel |
| **`env.sh`** | Loads all resource names (bucket, queue URL, cluster ARN) into environment variables |
| **`run_tests.py`** | Runs determinism tests — same input three times → same output three times |
