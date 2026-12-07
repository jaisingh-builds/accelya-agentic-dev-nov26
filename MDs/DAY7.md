# DAY 7 - Module 7: Agentic Development Using AWS
### Topic: Decide Once. Trace Every Failure.
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Tue 1 Dec, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What this day is about:**

Day 7 is about building a **refund decision system** for airline tickets. When a passenger cancels a ticket, the system must:
- Decide whether to **APPROVE**, **REJECT**, or send it for **MANUAL REVIEW**
- Make sure the same decision is made **only once** — even if the event (cancellation request) arrives multiple times
- Keep a **trail (log)** of every failure so engineers can investigate without opening the actual message

**Key phrase on the slide:** _"Decide once. Trace every failure."_

This means:
- Each cancellation event gets **exactly one decision** stored
- If anything goes wrong, engineers can **rebuild the story from logs alone**

**Where does Day 7 fit?**
- Day 6: Events (cancellation requests) arrived and were stored. No decisions were made.
- Day 7: Those events are now **decided** — APPROVE, REJECT, or MANUAL_REVIEW.
- Day 8: An AI model (SageMaker) will join to score risk inside the decision.

---

## Slide 2 - What's New Today

**Three new things introduced today:**

### 1. Idempotency (event_id + payload hash)

**What is Idempotency?**
Idempotency means: doing the same thing multiple times gives the **same result** as doing it once.

**Simple Example:** You click "Pay Now" twice by mistake. The payment should still happen only once. The system is idempotent — it ignores the duplicate.

**How it works here:**
- Every cancellation event has a unique `event_id`
- The system also computes a **payload hash** — a fingerprint of the event's data
- If the same `event_id` with the same hash arrives again → **skip it** (already decided)
- If the same `event_id` arrives but with **different data** → it's a **conflict** (flag it)

### 2. State — The Ticket State Machine

**What is a State Machine?**
Think of a vending machine. It has states: "waiting for money", "item selected", "dispensing". Each action moves it to the next state. You can't skip steps.

**Here:** A ticket also has states — it tracks where the ticket is in the refund lifecycle. Using **DynamoDB** (AWS database), the system tracks each ticket's current state so it is never refunded twice.

**What is DynamoDB?**
DynamoDB is AWS's fast, scalable database — like a smart spreadsheet in the cloud. Each row is identified by a unique key (like `ticket_number`).

**What is Optimistic Locking?**
Instead of "locking" a row and blocking others, optimistic locking says: "I'll read the data and remember its version number. When I write, I'll check if the version is still the same. If someone changed it, I'll retry." This avoids two people updating the same ticket at the same time.

### 3. The Trail — Every Failed Attempt, Logged

**What is a Trail?**
Imagine a trail of breadcrumbs. If a decision fails, the system leaves a log entry at every attempt. Later, an engineer can follow those breadcrumbs to understand what happened — without opening the actual message.

**What is Logs Insights?**
AWS CloudWatch Logs Insights is a tool that lets you **search and query your logs** — like using Google Search but for your application's log files.

### Contract Change: Logging Contract v1.2 adds `code_version`

**What is a Logging Contract?**
It's an agreement about what every log line must contain. Like a form that must be filled out completely. If a required field is missing, the log is rejected.

**What is `code_version`?**
It's the version of the code that made the decision (a short Git commit ID). This way, if a bug is found later, engineers know exactly which version of the code was running.

---

## Slide 3 - By 13:30 You Will Be Able To

**Six things you will accomplish today:**

| # | Task | What it means |
|---|------|---------------|
| 01 | Choose a pattern, on evidence | Pick between two ways to build the decider, based on facts |
| 02 | Write a pure decision | Build `decide()` — the function that applies rules and returns APPROVE/REJECT/MANUAL_REVIEW |
| 03 | Make it idempotent | Ensure one decision per event, even if the event arrives multiple times |
| 04 | Prove 13 stories | Run 13 test scenarios and confirm all pass |
| 05 | Rebuild a dead-letter trail | Use CloudWatch Logs Insights to reconstruct what happened to a failed message |
| 06 | Get paged by an alarm | Set up a CloudWatch Alarm so that when messages pile up, ops team gets notified |

---

## Slide 4 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity |
|------|----------|
| 09:30 | Sync and deploy — get Day 7 code, deploy the stack (~5 min) |
| 09:45 | Part 1: Patterns — Direct Consumer vs Orchestrator, Demo 1, Lab 1 |
| 10:25 | Part 2: The Decision — ticket state machine, Lab 2 |
| 11:10 | Break (15 min) |
| 11:25 | Part 3: Idempotent Decider — at-least-once delivery, Demo 2, Lab 3 |
| 12:35 | Part 4: The Trail — dead-letter trail, alarms, Demo 3, Labs 4–5 |

**Key terms on this slide:**

- **Stack:** A collection of AWS resources (Lambda, DynamoDB, SQS, etc.) deployed together as a group
- **Demo:** Instructor shows it live; you watch
- **Lab:** You build it yourself

---

## Slide 5 - Lab 0: Step-by-Step Playbook (Sync and Deploy)

**This is the setup lab** — get the code ready and deploy to AWS before the class starts.

---

### Step 1: Activate virtual environment and push Day 6 work

```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
git add day6; git commit -m "m6: $L"; git push
```

**What this does:**
- `source .venv/bin/activate` — Activates a **Python virtual environment**. Think of it as switching into a special room where only the right tools are available, so they don't interfere with other projects.
- `source day1/scripts/env.sh <id>` — Loads your personal environment variables (your learner ID, AWS region, resource names, etc.) so commands know who you are.
- `git add day6` — Stages all Day 6 files for saving.
- `git commit -m "m6: $L"` — Saves a snapshot of your work with a label. `$L` is your learner ID.
- `git push` — Sends your saved work to the shared Git server (remote repository).

**What is Git?**
Git is a version control system — like Google Docs with tracked changes but for code. Each "commit" is a save point you can go back to.

**Expected output:** Three steps succeed, even if nothing changed.

---

### Step 2: Pull latest code and create today's branch

```bash
git checkout main && git pull
git checkout -b day7-$L
pip install -q -r requirements.txt
```

**What this does:**
- `git checkout main` — Switches to the main (shared) branch of the codebase.
- `git pull` — Downloads the latest updates from the shared server.
- `git checkout -b day7-$L` — Creates a new personal branch named `day7-<your-id>`. Like making a personal copy of the shared document to work on.
- `pip install -q -r requirements.txt` — Installs all Python libraries your code needs. `requirements.txt` lists them, `pip` downloads them.

**Expected output:** You now have the Day 7 starter folder which contains Day 6's schema and modules, plus logging contract version 1.2.

---

### Step 3: Run the scoreboard (tests)

```bash
python3 day7/tests/run_tests.py
```

**What this does:** Runs all tests for Day 7. At the start, you have 0 passing — this is normal and expected. The tests are your targets.

**Expected output:** `decide 0/24, decider 0/18` — means 0 tests pass out of 24 and 18 respectively. Keep going — you'll make them pass through the labs.

---

### Step 4: Verify your AWS identity

```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text
```

**What this does:**
- `export AWS_PROFILE=accelya` — Tells your terminal to use the "accelya" AWS credentials profile (your login identity for AWS).
- `aws sts get-caller-identity` — Asks AWS: "Who am I?" and returns your account number.

**What is STS?**
STS stands for **Security Token Service**. It's AWS's identity verification system. `get-caller-identity` is like asking for your own employee badge ID.

**Expected output:** Your AWS account number (the one shown in Pluralsight).

---

### Step 5: Deploy the stack (~5 minutes)

```bash
source day7/scripts/env.sh <id>
cd day7 && python3 scripts/render_template.py && sam build … && sam deploy \
  --stack-name $S $F --parameter-overrides LearnerId=$L \
  CodeVersion=$(git rev-parse --short HEAD)
```

**What this does (step by step):**

1. `source day7/scripts/env.sh <id>` — Loads Day 7-specific variables (stack name, bucket name, table names, etc.)
2. `python3 scripts/render_template.py` — Generates the final `template.yaml` file by filling in your learner ID and other values into a template.
3. `sam build` — Packages your Python code and prepares it for upload to AWS. SAM = **Serverless Application Model** (AWS tool for deploying serverless apps).
4. `sam deploy` — Deploys everything to AWS. It:
   - Uploads your code to **S3** (file storage)
   - Creates or updates a **CloudFormation stack** (the blueprint of your AWS resources)
   - Creates all the resources defined in `template.yaml`

**What is SAM?**
AWS SAM is a tool that makes it easier to deploy serverless applications (Lambda functions, APIs, queues, etc.) by writing a simple YAML file instead of clicking around in the AWS console.

**What is CloudFormation?**
CloudFormation is AWS's infrastructure-as-code service. You write a YAML/JSON file describing what resources you want (Lambda, DynamoDB, SQS queues, etc.) and CloudFormation creates them all for you.

**Resources created by this deploy (from `template.yaml`):**
- **Lambda function** (`accelya-m7-<id>-refund-decider`) — the Python code that processes decisions
- **DynamoDB tables** — `IDEM` (idempotency store) and `TICKETS` (ticket state store)
- **SQS queues** — main queue (`Q`) and dead-letter queue (`DLQ`)
- **SNS topics** — `OPS` (ops alerts) and `INBOX` (reviewer inbox)
- **Kinesis Data Firehose streams** — for archiving events and decisions to S3
- **API Gateway** — HTTP endpoint to receive cancellation events
- **CloudWatch Alarms** — to monitor the DLQ and queue depth
- **S3 bucket** (`B`) — for storing archived events and decisions
- **IAM Roles** — permissions for Lambda to access DynamoDB, SQS, SNS, Firehose

**What is IAM?**
IAM stands for **Identity and Access Management**. It controls who (or what service) can do what in AWS. The Lambda function gets an IAM Role that says "this Lambda is allowed to read/write to these specific DynamoDB tables and publish to these SNS topics."

**Parameter `CodeVersion=$(git rev-parse --short HEAD)`:** This gets the short Git commit hash (like `b130926`) and passes it to the Lambda as an environment variable. This pins exactly which version of code is running.

**Expected output:** `Successfully created/updated stack - accelya-m7-<id>`

---

### Step 6: Print resource names

```bash
source day7/scripts/env.sh <id>
```

**Expected output:** Prints your environment variables — the names of all created resources:
- `API` — URL of your API Gateway
- `Q` — Name of the main SQS queue
- `DLQ` — Name of the dead-letter queue
- `INBOX` — Name of the reviewer SNS inbox
- `OPS` — Name of the ops-alerts SNS topic
- `IDEM` — Name of the idempotency DynamoDB table
- `TICKETS` — Name of the ticket-state DynamoDB table
- `B` — Name of the S3 bucket
- `FN` — Name of the Lambda function
- `ALARM` — Name of the CloudWatch alarm

---

## Slide 6 - Sync (Part 1 Intro)

This is just the transition slide introducing **Part 1: Patterns**.

---

## Slide 7 - Part 1: Patterns Overview

**Part 1 covers:**
- Two ways to build a refund decider
- How to pick the right one using evidence (not guessing)
- How the decider is split into service modules

**Services modules (steps 5a–5h):** The decider is broken into 8 small steps, each doing one job. This makes it easier to test and understand.

---

## Slide 8 - Concept 1: Direct Consumer vs Orchestrator

**The big question on this slide:** When a cancellation event arrives, how should the system process it? There are two design choices:

---

### What is a "Direct Consumer"? (Option A)

Imagine a single cashier at a billing counter. A customer (cancellation event) walks in, the cashier handles everything — checks the ticket, decides the refund, records the result — all by themselves, from start to finish. That cashier is the **Direct Consumer**.

In AWS terms: **Lambda** (your Python code) directly reads the cancellation event from the SQS queue and handles all 8 steps (5a to 5h) itself.

**What is SQS?**
SQS = **Simple Queue Service**. Think of it as a waiting room or a ticket counter with numbered tokens. Cancellation requests (events) sit in this queue and wait to be picked up and processed. Lambda reads from this queue one batch at a time.

**What is FIFO?**
FIFO = **First In, First Out**. Like a queue at a government office — whoever arrives first gets served first. In our system, all cancellation events for the same booking (PNR) must be processed in the order they arrived. FIFO ensures this.

**What is PNR?**
PNR = **Passenger Name Record**. It's the booking reference — the unique ID that ties together a passenger's flight booking. Example: `QX1234`. All events (cancellations, changes) for one booking share the same PNR.

---

### What is an "Orchestrator"? (Option B)

Now imagine instead of one cashier, there is a **manager** (Step Functions) who:
1. Receives the customer
2. Assigns them to cashier 1 for verification
3. Then sends them to cashier 2 for the decision
4. Then sends them to cashier 3 for recording

The manager "orchestrates" (coordinates) each step. That manager is the **Orchestrator**.

In AWS terms: **AWS Step Functions** is a workflow engine. You define a sequence of steps in a JSON/YAML file, and Step Functions automatically moves the event from one step to the next, tracking progress, handling retries, and recording each state.

**What is AWS Step Functions?**
It's like a flowchart that runs in the cloud. Each box in the flowchart is a "state" (a task to do), and Step Functions moves the event through the boxes automatically. You don't write the "move to next step" logic — Step Functions does it for you.

---

### Side-by-Side Comparison (explained simply)

| What we care about | Option A: Direct Consumer (Lambda alone) | Option B: Orchestrator (Step Functions) |
|---|---|---|
| **Does order get preserved?** | YES — The FIFO queue holds the next event until Lambda fully finishes the current one for that PNR | NO (by default) — Step Functions starts and immediately says "I'll handle it" to SQS, so SQS moves on. The queue doesn't wait. |
| **What happens when it fails?** | The event goes back to the SQS queue; the same PNR's other events wait their turn | SQS already removed the message; failures are managed inside Step Functions — the DLQ trail goes dark |
| **Cost for 50,000 events/day** | A few cents/day (Lambda charges per millisecond of run time) | ~$300/month (Step Functions Standard costs $25 per 1 million state transitions; 50k/day × 8 steps = ~1.5M transitions/month) |
| **How easy is local testing?** | Very easy — write simple Python tests with fake data, runs in 0.1 seconds | Harder — needs AWS's TestState API or complex mocking of Step Functions |
| **Adding an AI model later (Day 8)** | One extra line of code inside the existing Lambda function (step 5e) | One extra "state" (box) in the Step Functions definition file |

---

### Key Facts Explained

**Fact 01 — Why order matters and why Option A wins:**

Imagine two cancellations for the same booking arrive:
- Event 01: "Cancel ticket, refund INR 2000"
- Event 02: "Cancel again (duplicate), different amount"

If Event 02 is processed before Event 01, the wrong decision is made. Order matters.

In **Option A**: The FIFO queue groups all events for one PNR together. Lambda processes event 01 completely before even seeing event 02. Order is guaranteed.

In **Option B** (async start): When an event arrives, Step Functions says "Got it, I'll handle it" and immediately signals SQS to remove the message. It then processes it in the background. If two events arrive close together, Step Functions can start both at nearly the same time — order is NOT guaranteed.

**Fact 02 — Sync Express (the fix for Option B, but more complex):**

There IS a way to make Step Functions preserve order: use **Sync Express** mode (`StartSyncExecution`). This makes Step Functions say "I'll handle it and wait here until I'm done" before signaling SQS. So SQS knows not to move on until the workflow finishes.

But — this adds complexity, costs more, and has time limits. The reference document already says Step Functions is a non-goal for this day, and Lab 1 verifies this claim with evidence.

**Fact 03 — Retries in Option B are "invisible" to our monitoring:**

In **Option A**: If Lambda fails, the event goes back to SQS. SQS retries it. After 5 failures, it moves to the **DLQ** (Dead-Letter Queue — a separate queue that holds failed messages). Our monitoring watches the DLQ and raises an alarm.

In **Option B**: Once Step Functions takes the message, SQS considers it "done and gone." If Step Functions fails internally, it retries within its own world. The DLQ never sees those failures. Our trail (the log-based debugging system) can't track them. It becomes much harder to investigate failures.

**Fact 04 — When would you actually choose Option B?**

Step Functions is excellent when a process needs to **wait for days** between steps. Example: a high-value refund that needs a human manager to approve over email within 48 hours. Lambda has a 15-minute maximum run time — it can't wait 48 hours. Step Functions can pause indefinitely and resume when the manager responds. For a 200-millisecond refund decision like today's, it's overkill.

**Fact 05 — You score both options in Lab 1:**

The slide shows 6 criteria. Lab 1 asks you to score both options on each criterion with a real fact (not just your opinion), and choose one with a single deciding reason.

---

## Slide 9 - Concept 2: Service Modules (Steps 5a–5h)

**Why break into 8 steps?**
Instead of writing one big messy function that does everything, the decider is split into 8 small focused steps. Each step has exactly one job. This makes it easier to test each step independently, easier to find bugs, and easier to swap one step without breaking the others.

Think of it like an assembly line in a factory: each station does one specific job, in a fixed order, and passes the work to the next station.

**The 8 steps and what each one actually does:**

| Step | Name | Plain English explanation |
|------|------|--------------------------|
| **5a** | Archive | Save a copy of the raw incoming event to S3 (via Firehose). This is your safety net — if something goes wrong, the original event is never lost. |
| **5b** | Idempotency check | Look up the `event_id` in the DynamoDB idempotency table. Has this event been decided before? If yes → skip. If no → continue. |
| **5c** | Validate | Check that the event's data follows the agreed format (the schema). Like checking that a form has all required fields filled in correctly. |
| **5d** | Load | Fetch two pieces of data needed to make the decision: (1) the ticket's current state from DynamoDB, and (2) the booking's details from the reference data. |
| **5e** | Decide | Apply all the business rules (the ticket state machine from Slide 13) and return a decision: APPROVE, REJECT, or MANUAL_REVIEW. This is the ONLY step with business logic. |
| **5f** | Commit | Write the decision to the idempotency table AND update the ticket's state in DynamoDB — both together in one single transaction. Either both succeed, or neither does. |
| **5g** | Emit | Publish (broadcast) the decision to two places: (1) Firehose → S3 for archiving, and (2) SNS so subscribers (like the reviewer inbox or payments system) receive it. |
| **5h** | Mark | Update the idempotency record to say `emitted = true`. This tells future retries: "this decision was already published, skip the emit step." |

**What is Firehose?**
Amazon Kinesis Data Firehose is like a conveyor belt for data. It collects incoming records and automatically delivers them to S3 (your storage bucket) in batches. You don't need to write code to manage files — Firehose handles batching, compression, and delivery for you.

**What is SNS?**
Amazon SNS (Simple Notification Service) is like a group broadcast system. When you publish one message to SNS, it gets sent to ALL subscribers at the same time. Think of it as a WhatsApp group where the sender is the Lambda function and the group members are the reviewer inbox, the payments system, etc.

**The 4 ordering rules — why the order of steps matters:**

**Rule 1 — Archive (5a) always goes first:**
Before anything else, save the raw event. If Firehose fails here, the Lambda raises an error and the entire batch goes back to SQS for retry. Nothing was decided yet — so it's completely safe to retry. No data is lost.

**Rule 2 — Validate (5c) before Idempotency (5b):**
This seems backwards — why check for duplicates (5b) after validating (5c)? Because to check for a duplicate, you need the `event_id` from the event. But you can only get the `event_id` after parsing and validating the event. So validate first, then use the parsed `event_id` to check idempotency.

**Rule 3 — Only step 5e contains business rules:**
All other steps just move data around. If a bug is found in a rule (e.g., "we're approving when we should reject"), you know exactly where to look — only `decide()` in step 5e. The bug cannot hide inside plumbing code.

**Rule 4 — Emit (5g) before Mark (5h):**
If Lambda crashes between emitting and marking, the next retry will re-emit — which is fine, it's the same identical message. But if Lambda crashed after marking but before emitting, the decision would be recorded as "done" but never actually published. The reviewer would never see it. So always publish first, mark second.

---

## Slide 10 - Demo 1: Two Variants, One HITL Review

**What is HITL?**
HITL stands for **Human-In-The-Loop**. It means a human reviews and approves something before it goes forward. Here, the HITL Review Template is a scoring sheet used to compare the two design options.

**Demo steps the instructor shows:**

1. Ask the AI assistant to generate both designs (Direct Consumer and Orchestrator) with no recommendation — just the facts.
2. Find the order claim in Option B: "Step Functions preserves FIFO order" — check if this is true. It's NOT: `StartExecution` (async) returns immediately.
3. Find the cost claim: Standard Step Functions = $25 per million state transitions. At 50,000 events/day × 8 transitions = $300/month.
4. Score row 1 together using the template file: `day7/design/m7-lab1-$L.md`

**Command shown:**
```bash
cp day7/design/m7-lab1.template.md day7/design/m7-lab1-$L.md
```
This copies the scoring template into your personal file. `$L` is your learner ID.

---

## Slide 11 - Lab 1: Pick a Processor Pattern

**Your mission:**

1. Use an AI assistant (Devin or Copilot Chat) to generate both designs with no recommendation
2. Score both on 6 criteria in `day7/design/m7-lab1.template.md` — each row needs a fact, not just an opinion
3. Check at least one AWS claim against official AWS documentation — write down what the assistant got wrong
4. Choose one design, name the single deciding fact, commit and push

**Stretch goal:** When would you pick Step Functions (Option B) for an Accelya flow? Name a specific flow and the wait involved (e.g., a human approval that takes days).

**Time:** 20 minutes | **Who:** Pairs, no AWS needed | **You ship:** `day7/design/m7-lab1-<you>.md`

---

## Slide 12 - Part 2: The Decision (Intro)

**Part 2 covers:**
- The ticket state machine — the rules for which state a ticket can move to
- Determinism and money — how to ensure the same calculation always gives the same result
- Lab 2: build `decide()` to pass 24 test cases

**What is `decide()`?**
It's the Python function that takes an event (cancellation), the ticket's current state, and booking reference data — and returns a decision: APPROVE, REJECT, or MANUAL_REVIEW.

**Pure function:** `decide()` is "pure" — it has no side effects. It doesn't write to a database, call AWS, or log anything. Same inputs → same output, every time, forever.

---

## Slide 13 - Concept 3: The Ticket State Machine

**What is a State Machine?**
A state machine is a system that can be in one of a fixed set of states, and strict rules control how it moves from one state to another.

**Simple analogy:** Think of a traffic light. It has 3 states: Red, Green, Yellow. The rules say it can only go Red → Green → Yellow → Red. It can never jump from Red to Yellow directly. And you can't have it be both Red and Green at the same time.

Similarly, a ticket in this system has states, and once it moves to a state like REFUNDED, it can never be refunded again — the state machine won't allow it.

---

**The 4 ticket states:**

| State | What it means in plain English |
|-------|-------------------------------|
| `NONE` | Fresh ticket — no refund decision has been made yet |
| `REVIEW` | A human reviewer needs to look at this — decision is pending human action |
| `REFUNDED` | The refund was approved and recorded in the system (payment happens separately) |
| `CLOSED` | The ticket is closed with a rejection — no refund (e.g., no-show, flight already departed) |

---

**The Decision Rules (read top to bottom, first match wins):**

The system checks these rules in order. The first rule that matches determines the outcome. It doesn't check the remaining rules.

**Rule 1 — R-STALE (checked first, for any ticket state):**
> "Is this event older than the last event we already processed for this ticket?"

**Example:** Ticket for PNR QX1234. Event 03 (sent at 10:00am) already got processed and moved the ticket to CLOSED. Now Event 02 (sent at 09:55am) arrives late — perhaps delayed in the network. Event 02 is older (09:55 < 10:00) so it's "stale." Decision: REJECT R-STALE. The ticket state doesn't change.

**Rule 2 — R-DUPREFUND (for tickets already in REVIEW, REFUNDED, or CLOSED):**
> "Has this ticket already been decided?"

**Example:** Ticket already REFUNDED. A new cancellation request arrives for the same ticket. The system says: "We already handled this." Decision: REJECT. The ticket state doesn't change.

**Rule 3 — R-FAREMISMATCH (for fresh tickets — NONE state):**
> "Does the fare amount or currency in the event match what's in our booking records?"

**Example:** The event says the fare is INR 5000, but our booking record says INR 4500. Someone may have sent wrong data. Decision: MANUAL_REVIEW — a human must check. Ticket moves to REVIEW state.

**Rule 4 — R-NOSHOW / R-DEPARTED (for fresh tickets):**
> "Did the passenger not show up? Or has the flight already departed?"

**Example:** Passenger didn't board and the flight has left. No refund applies. Decision: REJECT. Ticket moves to CLOSED state.

**Rule 5 — R-UNKNOWN (for fresh tickets):**
> "Is the fare class (like Business, Economy, Saver) something we don't recognize?"

**Example:** The event has fare class `XZ99` which doesn't exist in our policy. We don't know the refund rules for it. Decision: MANUAL_REVIEW. Ticket moves to REVIEW state.

**Rule 6 — R-HIGHVALUE (for fresh tickets with a known fare class):**
> "After calculating the refund amount and rounding it properly, is it above the high-value threshold?"

**Example:** Fare is INR 70,000 × 75% (Saver refund policy) = INR 52,500. Threshold is INR 50,000. The refund is too large to auto-approve — a human should verify. Decision: MANUAL_REVIEW. Ticket moves to REVIEW state.

**Rule 7 — APPROVE (for fresh tickets where refund is below threshold):**
> "The refund amount is calculated, rounded, within the allowed limit — approve it."

**Example:** Fare is INR 1000 × 75% = INR 750. Threshold is INR 50,000. INR 750 is well below — safe to auto-approve. Decision: APPROVE. Ticket moves to REFUNDED state.

---

**Key terms explained in context:**

**What is `event_id`?**
Every cancellation event gets a unique ID like `evt-QX1234-01`. The number at the end (01, 02, 03) helps order events for the same ticket. When two events have the same timestamp, the one with the smaller ID is treated as "older."

**What is `cancellation_timestamp`?**
This is the time the passenger clicked "Cancel" — recorded in the event data itself. The system uses this time for ordering, NOT the current time when Lambda runs. This is important because if you replayed this event 6 months later, the decision would still be the same (the cancellation timestamp doesn't change).

**What is Optimistic Locking (version)?**
DynamoDB stores a `version` number with each ticket record. When Lambda reads a ticket, it notes the version (say, version 3). When it writes the update, it says "only update if version is still 3." If another Lambda processed a different event for the same ticket in the meantime and changed it to version 4, our write fails. We then re-read the ticket (now version 4) and try again. This prevents two processes from overwriting each other.

**What is `fare_class`?**
The category of a seat/ticket — like Economy Saver, Business, Flex. Each fare class belongs to a "family" (group) with its own refund policy (e.g., Saver = 75% back, Business = 100% back, No-Refund = 0%). If the fare class isn't in any known family → R-UNKNOWN.

**R-HIGHVALUE — Why does the ROUNDED amount matter?**
The rule is: calculate refund, round it properly, THEN compare with the threshold. Example: Fare INR 66,666.66 × 75% = 49,999.995. Rounded up (HALF_UP) = 50,000.00. Threshold is exactly 50,000.00. Since 50,000 >= 50,000, it's high-value → MANUAL_REVIEW. If you compared before rounding (49,999.995 < 50,000), you'd incorrectly approve it.

**REFUNDED ≠ payment sent:**
When a ticket is marked REFUNDED, it just means the system approved it and recorded the decision. The actual money transfer happens in a separate downstream payments system (connected via SNS). Day 7 only covers the decision — not the payment.

---

**Key design phrases from Slide 13 — explained:**

**"Stale first":**
The R-STALE rule is always checked before every other rule, regardless of the ticket's state. Why? Because a stale event arriving late (out of order) must be rejected immediately — if you let it pass and apply its old data to the ticket, you could undo a correct decision that was already made. Checking staleness first protects every downstream rule from acting on outdated information.

**"Business time, not now()":**
The system uses the `cancellation_timestamp` from the event itself — the moment the passenger clicked "Cancel" — NOT `datetime.now()` (the current clock time when Lambda runs). This is called **business time**: the time the business action happened, as recorded in the data. If you used `now()`, replaying the same event next week would produce a different result. Using the event's own timestamp guarantees the decision is deterministic — the same inputs always produce the same output, no matter when Lambda runs.

**"The booking is the truth":**
When checking fare amount or currency (Rule R-FAREMISMATCH), the system compares the event's claim against the booking record fetched from reference data (loaded in step 5d). The **booking record is the authoritative source** — it reflects what was actually sold. If the event disagrees with the booking, the event is not trusted. A human must review. The phrase means: don't believe the incoming event blindly; the booking record is the ground truth.

**"Every row writes a decision":**
Every time `decide()` runs and returns a result, that result is written as a record — to the idempotency table (step 5f) and to the decision archive (step 5g). There are no silent or in-memory-only decisions. If a row (ticket) was processed, there is always a corresponding written record. This makes every decision traceable and auditable — engineers can always look up what was decided and why.

**"REFUNDED = approved":**
The `REFUNDED` state does NOT mean money has been transferred to the passenger. It means: the system **approved** the refund request and recorded that approval. The state name refers to the decision, not the payment. Actual money movement is handled by a separate payments system downstream (notified via SNS). This separation keeps the decision service simple and testable — it only decides, it never pays.

---

## Slide 14 - Concept 4: Determinism and Money

**What is Determinism?**
Determinism means: same inputs → same output, always. If you run `decide()` today and replay the same event 6 months later, you get exactly the same result.

**Three example test cases from `day7/data/decide_cases.json`:**

**Case 1: `saver_half_up`**
- Fare: `"1000.06"`, fare class: Saver (75% refund)
- Calculation: 1000.06 × 75% = 750.045
- Rounded with HALF_UP: **750.05** (rounds the .045 up)
- Result: APPROVE R-SAVER with refund `"750.05"`
- Note: HALF_EVEN rounding would give 750.04 — wrong!

**Case 2: `saver_rounds_to_threshold`**
- Fare: `"66666.66"`, Saver 75%
- Calculation: 66666.66 × 75% = 49999.995 → rounded = **50000.00**
- Threshold (INR): 50000.00
- Compare the **rounded** amount, not the raw one → 50000.00 >= 50000.00 → MANUAL_REVIEW R-HIGHVALUE

**Case 3: `stale_tie_by_event_id`**
- Event timestamp: 04:13:00, event_id: `evt-A-01`
- Ticket's last timestamp: 04:13:00, last_event_id: `evt-A-02`
- Same time but `evt-A-01` < `evt-A-02` alphabetically → `evt-A-01` is treated as older → REJECT R-STALE

**Key rules for money:**

**Decimal, not float:**
- `float` in Python has tiny rounding errors: `0.1 + 0.2 = 0.30000000000000004`
- `Decimal` with `ROUND_HALF_UP` is exact. All money values are strings in and out.

**What is ROUND_HALF_UP?**
When a number is exactly halfway (like 0.5), round UP. Example: 0.045 → 0.05. ROUND_HALF_EVEN (the default) would round to the nearest even digit, giving different results.

**What is `quantize`?**
`quantize` is the Python `Decimal` method that applies rounding to a fixed number of decimal places. Example: `Decimal("750.045").quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)` → `750.05`. It is how you enforce the exact precision rule on money values.

**What is a "Saver" fare?**
Saver is a fare class family (a category of tickets) with a partial refund policy — typically 75% of the fare back. Other families include Business (100% back) and No-Refund (0% back). The refund percentage for each family is in `ref/policy.json`, not hardcoded.

**What is a replay?**
Replaying means deliberately re-sending old archived events through the system again — for example, to test a new version of the rules, or to recover from a bug. The event data is the same as before; only the time it arrives in Lambda differs. Because the system uses `cancellation_timestamp` (business time, not now()), and stores decisions by `event_id`, a replay either finds the existing decision (duplicate-skipped) or decides correctly as if for the first time.

**`rules_sha256` and `ref_data_sha256`:**
These are fingerprints (hash values) of the rules file and reference data file used to make the decision. Stored in the decision record. If a replay uses different rules, the hashes won't match — proof that something changed.

**`code_version`:** The Git commit hash — proves which version of `decide()` made the decision.

**Thresholds in `ref/policy.json`:** The high-value thresholds (INR 50000.00, USD 600.00) are in a config file, not hardcoded in the Python code. This means they can be updated without changing the code.

---

## Slide 15 - Lab 2: decide() — Rules and State Machine

**Your mission:**

1. Use an AI assistant to write `day7/src/decider/decide.py` — the docstring in that file is the full specification, follow it exactly
2. Run `python3 day7/tests/run_tests.py` — each failing test tells you which rule is wrong
3. Reach **24/24** (23 golden cases + 1 determinism test)
4. Commit and push `decide.py`

**Rule:** Fix the code when tests fail. Never change the test cases — they represent what the spec says.

**Time:** 30 minutes | **Who:** Pairs, local only (no AWS needed)

---

## Slide 16 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- `run_tests.py` shows decide **24/24**
- No `float` anywhere in `decide.py` — only `Decimal` with `ROUND_HALF_UP`
- No `datetime.now()`, no `boto3`, no `logger` in `decide.py` (it's a pure function)
- R-STALE is checked before the ticket's state rules
- Pushed with commit message: `m7 lab2: <you> decide 24/24`

**Common mistakes and fixes:**

| Error | Cause | Fix |
|-------|-------|-----|
| `saver_half_up: 750.04` | Using `float` or ROUND_HALF_EVEN | Use `Decimal(fare_str) × pct / 100`, then `quantize(…, ROUND_HALF_UP)` |
| `saver_rounds_to_threshold: APPROVE` | Comparing before rounding | Round first, then compare with threshold |
| `mismatch_before_rules fails` | Day 2 rules ran before booking check | The booking match check comes before all other rules |
| `must not mutate inputs` | Writing into the `event` or `ticket` dict | Build a new value and return a `Decision` object |

---

**What is `mutate`?**
To mutate means to change something in place. If your code modifies the `event` or `ticket` dict passed in, those changes affect the original object — causing unexpected bugs. Build a new `Decision` object instead, leaving inputs untouched.

**What is a `Decision` object?**
A simple Python object that holds the outcome of `decide()`: the decision code (APPROVE / REJECT / MANUAL_REVIEW), the rule that fired (e.g., R-STALE), and computed values like refund amount. Returning a typed object makes the result explicit and testable.

---

## Slide 17 - Part 3: Idempotent Decider (Intro)

**What is "at-least-once delivery"?**
AWS messaging services like SQS, Firehose, and SNS make a promise: "We will deliver your message at least once." But there's a catch — "at least once" means it could also be twice, or three times. There's no guarantee of exactly once.

**Why does this happen?**
Imagine you send a letter and the postal service loses the delivery receipt. To be safe, they deliver the letter again. The same thing happens in AWS: if SQS isn't sure your Lambda acknowledged a message (e.g., Lambda crashed right after processing), SQS sends the message again to be safe.

**Real-world example:** Think of an ATM. You insert your card, type your PIN, enter the amount, and press "Withdraw." The ATM says "Processing..." but then the screen goes blank. Did it process or not? You press the button again. If the bank's system is not idempotent, you might get charged twice. A good bank system remembers "this exact request was already processed" and skips the duplicate.

**The goal here:** No matter how many times the same cancellation event arrives, the system gives exactly one stored decision — and doesn't decide twice.

**What is the `emitted` flag?**
A boolean field stored alongside each decision in the idempotency table. `emitted = false` means the decision was saved but not yet published to Firehose/SNS. `emitted = true` means it was fully published. This flag lets the system safely re-publish if Lambda crashes after saving but before publishing.

**What is `redrive`?**
Redrive means moving messages from the DLQ back into the main queue to be processed again. You do this after fixing the root cause of the failure (e.g., the booking system is back online). AWS SQS has a built-in "Start DLQ Redrive" feature for this.

**Part 3 covers:**
- Why exactly-once delivery is a myth (and what to do instead)
- How to store one decision using one atomic database transaction (all-or-nothing write)
- Why we publish (emit) the decision before marking it as "done"
- Demo 2 and Lab 3

---

## Slide 18 - Concept 5: At-Least-Once is the Contract

**"Exactly-once is a myth at scale."** — This means: in a large distributed system, you cannot guarantee a message is processed exactly one time. Instead, design your system to handle the same message arriving multiple times and still produce only one result.

**Five real scenarios where the same event arrives again:**

**Scenario 1 — Producer retries after 5 minutes:**
The API server that sent the cancellation event didn't get a confirmation back (maybe a network hiccup). After 5 minutes it retries. By now, SQS's automatic 5-minute deduplication window has closed, so SQS treats it as a new message and delivers it again.

What step 5b finds: The `event_id` is already in the DynamoDB idempotency table with the same hash.
Result: `refund.duplicate_skipped` — the event is silently ignored, no second decision made.

**Scenario 2 — Module 10 deliberately replays old events:**
In a future module, archived events from S3 will be replayed on purpose (e.g., to test a new version of the rules). The same event from 3 weeks ago arrives again.

What step 5b finds: Already stored, same hash.
Result: `refund.duplicate_skipped` — safe, no double-decision.

**Scenario 3 — Lambda crashed after committing (5f) but before publishing (5g):**
The decision was saved to DynamoDB (`emitted = false`), but Lambda died before it could publish to Firehose and SNS. SQS retries the message.

What step 5b finds: Stored, but `emitted = false` — not yet published.
Result: `refund.reemitted` — the system re-publishes the STORED decision (doesn't recalculate — just resends what was already decided).

**Scenario 4 — A manual redrive after fixing a bug:**
A message failed 5 times (e.g., the booking system was down) and ended up in the DLQ. An engineer fixed the bug and manually "redrives" (replays) the failed messages from the DLQ.

What step 5b finds: Not stored yet (it failed before step 5f each time).
Result: Decided normally — first time a decision is made for this event.

**Scenario 5 — Same `event_id`, but the data changed:**
A message arrives with `event_id = evt-QX1234-01` but the fare amount is different from before. This is suspicious — an event shouldn't change. It could be a data error or a correction attempt.

What step 5b finds: Same `event_id` but the payload hash is different — conflict!
Result: `R-CONFLICT` → `MANUAL_REVIEW` — a human must review this. The conflict gets its own separate `decision_id` so it's never mixed up with the original.

---

**Key terms explained:**

**`payload hash` (sha256):**
A hash is like a fingerprint of data. The system takes the entire event content, runs it through a mathematical formula (`sha256`), and gets a short string of letters and numbers. If even one character in the event changes, the hash is completely different. So `event_id` tells you "which event" and the hash tells you "is the content identical?"

**`dedup window` (5-minute SQS window):**
SQS FIFO queues have a built-in 5-minute protection: if the same message ID arrives twice within 5 minutes, the second copy is automatically dropped. This is SQS's own protection. But after 5 minutes, SQS treats it as a new message. That's why we also store decisions in DynamoDB — DynamoDB's idempotency check covers the full **90-day** window, long after SQS's 5-minute window expires.

**90-day replay window:**
DynamoDB records for decisions are kept for 90 days before they expire. So if the same event arrives again within 90 days, the system will recognize it as a duplicate and skip it. After 90 days, the record expires — but Module 10 is designed to only replay events within that 90-day window.

**`decision_id` for conflicts:**
When a conflict is detected, the system creates a NEW decision with a special ID format: `<event_id>-conflict-<first8charsofhash>`. This way, the conflict decision is tracked separately and never accidentally merged with the original decision.

**"Design for the second delivery":**
Assume every event will arrive at least twice. Build the system so the second (or third) arrival is harmless — not an afterthought, but the default design. The idempotency check in step 5b is that design.

**"Re-emit, never recompute":**
If a decision was already saved (`emitted = false`), re-send the stored decision — do not call `decide()` again. Re-running `decide()` could produce a different result if data or rules changed. The stored decision is the final truth.

**"A conflict gets its own id":**
When the same `event_id` arrives with different data, it is NOT treated as a correction to the original. It gets a brand-new `decision_id` (formatted as `<event_id>-conflict-<hash>`), keeping it completely separate so the two decisions can never overwrite each other.

**"Downstream dedups":**
Downstream systems (reviewer inbox, payments) may receive the same decision twice if Lambda re-emits after a crash. They handle this by checking the `decision_id` — if they've already seen it, they ignore the duplicate. The decider's job is only to ensure the decision is published at least once; deduplication is the downstream's responsibility.

**"After 90 days":**
DynamoDB idempotency records expire after 90 days (using DynamoDB TTL — Time To Live). After expiry, if the same event arrives again, the system treats it as new and decides again. Module 10 replays are intentionally kept within the 90-day window to avoid this.

---

## Slide 19 - Concept 6: One Transaction (5f)

**The problem — why two separate writes are dangerous:**

When a decision is made, two things must be saved:
1. The decision record → into the **idempotency table** (so we know this event was decided)
2. The ticket's new state → into the **tickets table** (e.g., move ticket from NONE to REFUNDED)

If you do these as two separate database writes and the Lambda crashes between them, you end up with one saved and one not. Example: idempotency record saved, but ticket state not updated. Now the system "thinks" the event was already decided (skips it on retry) but the ticket state is still NONE — corrupt state.

**The solution — a database "transaction" (all or nothing):**

A **transaction** means: "Do ALL of these writes together. If any single one fails, cancel all of them — as if none of them happened." This is like buying multiple items at a shop — either you pay for everything together, or you don't buy any of it.

In DynamoDB, this is done with `transact_write_items`.

**Code from `day7/src/decider/store.py`:**

```python
ddb.transact_write_items(TransactItems=[
    {"Put": {
        "Item": {event_id, payload_sha256, record, emitted: false},
        "ConditionExpression": "attribute_not_exists(event_id)"}},
    {"Update": {
        "UpdateExpression": "SET #s = :state, version = :next, …",
        "ConditionExpression": "version = :read"}}
])
```

**Breaking this down line by line:**

**`Put` (first write — save to idempotency table):**
- Saves the decision record (what was decided, by which rules, with what hashes) into the idempotency table
- `ConditionExpression: "attribute_not_exists(event_id)"` means: "Only save this IF the `event_id` doesn't already exist in the table." This is the guard against writing a duplicate decision. If the `event_id` already exists, this condition fails → entire transaction cancelled.

**`Update` (second write — update ticket state):**
- Updates the ticket's state (e.g., NONE → REFUNDED) and bumps the version number
- `ConditionExpression: "version = :read"` means: "Only update IF the version number is still what I read earlier." This is optimistic locking. If another Lambda updated this ticket in the meantime (version changed), this condition fails → entire transaction cancelled.

**What is `TransactionCanceledException`?**
This is the error DynamoDB throws when any condition in the transaction fails. It means: "I cancelled everything, nothing was written." The handler catches this error and goes back to step 5b to re-check whether the event was already decided by another concurrent Lambda. It retries up to 3 times. If it still fails after 3 tries, it raises the error so SQS retries the whole message.

**Special case — R-STALE decisions:**
For stale events (late arrivals), the ticket state should NOT change. Instead of an `Update`, the transaction uses a `ConditionCheck` — this just verifies the ticket's version hasn't changed, without modifying anything. The decision is still stored in the idempotency table (the event is recorded), but the ticket stays in its current state.

**IAM permissions — why they matter:**
The Lambda function needs permission to call `TransactWriteItems`. This requires three specific permissions on EACH table it touches:
- `PutItem` — to write new records
- `UpdateItem` — to update existing records
- `ConditionCheckItem` — to check conditions without writing

These are set in `template.yaml` in the Lambda's IAM role. If even one is missing, AWS rejects the call with `AccessDenied`.

**"Optimistic locking":**
Read the ticket's `version` number, then write back only if that version is unchanged. No row is ever locked or blocked. If two Lambdas collide, one wins (version still matches), the other fails (version changed) and retries. Fast and safe.

**"Who loses goes back to 5b":**
The Lambda whose transaction was cancelled (the loser of the collision) does not give up — it goes back to step 5b (idempotency check) to re-read the current state and try again from there. It retries up to 3 times before surfacing the error.

**"R-STALE doesn't move the ticket":**
When a stale event is rejected, the ticket's state must stay exactly as it is. The transaction uses a `ConditionCheck` (verify version, write nothing) instead of an `Update`. The decision is still recorded in the idempotency table, but the ticket is untouched.

**"Tested both ways":**
The transaction must be tested for both the success path (conditions pass, both writes succeed) and the failure path (condition fails, `TransactionCanceledException` raised, system recovers correctly). One test for each crash point — not just the happy path.

**"IAM per action":**
Each DynamoDB action (`PutItem`, `UpdateItem`, `ConditionCheckItem`) is a separate IAM permission. You cannot grant them in bulk — each must be listed explicitly in the IAM policy. Missing even one causes `AccessDenied` on the whole `TransactWriteItems` call.

---

## Slide 20 - Concept 7: Emit, Then Mark (5g, 5h)

**What do "emit" and "mark" mean?**

- **Emit (step 5g):** Publish (broadcast) the decision to the outside world — to Firehose (which saves it to S3) and to SNS (which sends it to subscribers like the reviewer inbox or payments system).
- **Mark (step 5h):** Update the idempotency record in DynamoDB to set `emitted = true`. This tells future retries: "this decision was already published — no need to publish again."

**Why must emit always happen BEFORE mark?**

Think of it like mailing a letter and then ticking the "sent" checkbox on your to-do list.

- **If you tick the checkbox FIRST (mark before emit):** You mark it as "done" but then your computer crashes before you actually mail the letter. The letter was never sent, but your to-do list says it was. The recipient never gets it — the decision is LOST.
- **If you mail the letter FIRST (emit before mark):** You send it, and then your computer crashes before you tick the checkbox. The letter was sent successfully. When you restart, you see the checkbox is not ticked, so you mail it again. The recipient gets two identical copies — but that's okay, because they can recognize the duplicate (same `decision_id`) and ignore the second one.

**"One decision, maybe said twice" — but never said differently or never said at all.**

**Crash scenarios — what happens at each crash point:**

| If Lambda crashes here… | What step 5b sees next time | What the system does |
|---|---|---|
| Before step 5f (nothing was saved) | Nothing stored | Runs the full decision again — same inputs → same result |
| After 5f, before 5g (saved but not published) | Stored with `emitted = false` | Re-publishes the STORED decision (doesn't recalculate — uses what's already in DynamoDB) |
| After 5g, before 5h (published but not marked) | Still shows `emitted = false` (mark didn't happen) | Re-publishes again — a second identical message goes out. Downstream uses `decision_id` to ignore the duplicate |
| After 5h (fully completed) | Stored with `emitted = true` | Skips everything — `refund.duplicate_skipped` logged |

**Key insight:** No crash scenario results in two different decisions OR zero decisions. The worst case is publishing the same decision twice — which is harmless.

**What "emit" actually sends (two destinations):**

1. **Firehose stream** — `PutRecord` sends the decision JSON to Kinesis Firehose, which batches it and writes a compressed (gzip) file to S3. This is the permanent archive — stored for years for audit and replay.

2. **SNS topic** — `Publish` sends a notification to SNS with a `decision` attribute (the value is APPROVE, REJECT, or MANUAL_REVIEW). Subscribers receive it immediately.

**What is an SNS filter / message attribute?**
When the reviewer inbox subscribes to the SNS topic, it sets a filter: "only deliver messages to me where `decision = MANUAL_REVIEW`." APPROVE and REJECT decisions pass through SNS but are NOT delivered to the reviewer inbox — they go to other subscribers (like the payments system). The filter prevents the reviewer from being flooded with auto-approved decisions.

**What is `correlation_id`?**
Imagine you ordered a pizza. The pizza shop gives you order number `ORD-4521`. Every person in the chain — the cook, the delivery driver, the billing system — writes `ORD-4521` on their log. If anything goes wrong, you search for `ORD-4521` and see the entire journey in one place.

`correlation_id` works the same way: a unique ID assigned to each cancellation event's journey. Every log line across every step writes the same `correlation_id`. You can search CloudWatch Logs for that ID and see everything that happened to that one event.

**What is PII?**
PII = **Personally Identifiable Information** — a passenger's name, email address, phone number, passport number. These are private data that should never appear in logs, never be emitted in messages, and never be stored in a way that can be accidentally exposed. The PNR (booking reference like QX1234) is masked as `QX****` in emitted messages so even that can't identify a person.

**"emit = two calls":**
Step 5g makes exactly two AWS calls in sequence: (1) `PutRecord` to Firehose → archives the decision to S3, (2) `Publish` to SNS → notifies subscribers. Both must succeed for emit to be complete. If either fails, the whole emit is retried.

**"The inbox filters":**
The reviewer SNS inbox has a subscription filter set to `decision = MANUAL_REVIEW`. Only those messages are delivered to it. APPROVE and REJECT flow through SNS to other subscribers (e.g., payments) but never reach the reviewer inbox — keeping it free of noise.

**"No PII leaves":**
The emitted decision message contains only identifiers (`ticket_number`, masked PNR like `QX****`, `decision_id`) — never passenger names, emails, fare amounts, or any personal data. This applies to both the Firehose archive and the SNS notification.

**"Firehose OK, SNS fails":**
If the Firehose call succeeds but the SNS call then fails, the whole emit step is treated as failed. Lambda raises an exception, SQS retries. On the next retry, Firehose receives the same record again (a duplicate in S3) but SNS finally succeeds. The S3 duplicate is harmless — the downstream deduplicates on `decision_id`.

**"Emit fails 5 times":**
If emit keeps failing (e.g., SNS is down) across all 5 SQS retry attempts, the message moves to the DLQ. The decision is already safely stored in DynamoDB (`emitted = false`). Once the engineer fixes the issue and redrives the message, the system re-emits the stored decision — no recomputation needed.

---

## Slide 21 - Demo 2: 13 Stories Through Your Deployed Decider

**The instructor deploys and runs 13 test scenarios ("stories") against the live AWS stack:**

**Step 1: Deploy and verify code version**
```bash
sam deploy … CodeVersion=$(git rev-parse --short HEAD)
aws lambda get-function-configuration --function-name $FN …
```
- `git rev-parse --short HEAD` — Gets the short commit hash (e.g., `b130926`)
- `get-function-configuration` — Reads the Lambda's settings including environment variables

**Expected:** `CODE_VERSION = b130926` (or your commit hash)

**Step 2: Publish the 13 stories**
```bash
python3 day7/scripts/publish_events.py --run $L-d7-001
```
- Sends 13 test events into the system (10 via API Gateway, rest directly to SQS)
- `--run $L-d7-001` — Labels this test run with your ID and run number

**Expected:** `HTTP 200: 10` (10 accepted by API)

**Step 3: Check decisions**
```bash
sleep 30; python3 day7/scripts/lambda_logs.py 10 \
  | python3 day7/scripts/check_decisions.py $L-d7-001
```
- Wait 30 seconds for Lambda to process all events
- `lambda_logs.py 10` — Fetches last 10 minutes of Lambda logs
- `check_decisions.py` — Compares actual decisions against expected outcomes

**Expected:** `13/13 ALL AS EXPECTED`

**Step 4: Check logging contract**
```bash
lambda_logs.py 10 | python3 day2/scripts/check_logs.py -
```
Verifies every log line has all required fields (v1.2 contract).

**Expected:** `v1.2 · CONFORMANT`

**Step 5: Check the reviewer inbox**
```bash
python3 day7/scripts/inbox.py $INBOX
```
Fetches messages from the SNS review inbox.

**Expected:** `4 × MANUAL_REVIEW, PNRs masked` (only cases needing human review)

**Step 6: Count stored items**
```bash
aws dynamodb scan --table-name $IDEM --select COUNT
aws dynamodb scan --table-name $TICKETS --select COUNT
```
- `dynamodb scan --select COUNT` — Counts all items in a DynamoDB table (like `SELECT COUNT(*) FROM table`)

**Expected:** `10 decisions · 8 tickets` (13 events, but some were duplicates/replays so only 10 unique decisions; 8 unique tickets updated)

---

## Slide 22 - Lab 3: Your Decider, Deployed

**Your mission:**

1. Use AI assistant to write `day7/src/decider/handler.py` — the docstring is the spec
2. Run `python3 day7/tests/run_tests.py` until `decide 24/24` and `decider 18/18` → push
3. Redeploy with `CodeVersion = your commit hash`, prove it on the Lambda configuration
4. Publish run `d7-001` and verify: `13/13`, CONFORMANT, 4 inbox messages, IDEM 10, TICKETS 8, 1 quarantined event

**Time:** 40 minutes | **Who:** Everyone, standard sandbox

---

## Slide 23 - Lab 3: Step-by-Step Playbook

**Step 1: Run tests and push**
```bash
python3 day7/tests/run_tests.py
git add day7 && git commit -m "m7 lab3: $L decider 18/18" && git push
```
**Expected:** `decide 24/24, decider 18/18 → READY TO DEPLOY`

**Step 2: Redeploy and verify code version**
```bash
sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD)
aws lambda get-function-configuration --function-name $FN …
```
**Expected:** Lambda's `CODE_VERSION` env variable = your short commit hash

**Step 3: Publish and check decisions**
```bash
python3 day7/scripts/publish_events.py --run $L-d7-001
sleep 30; python3 day7/scripts/lambda_logs.py 10 | python3 day7/scripts/check_decisions.py $L-d7-001
```
**Expected:** `13/13 ALL AS EXPECTED`

**Step 4: Check contract and inbox**
```bash
python3 day7/scripts/lambda_logs.py 10 | python3 day2/scripts/check_logs.py -
python3 day7/scripts/inbox.py $INBOX
```
**Expected:** `CONFORMANT · 4 reviews, masked`

**Step 5: Verify counts**
```bash
aws dynamodb scan --table-name $IDEM --select COUNT --query Count
aws dynamodb scan --table-name $TICKETS --select COUNT --query Count
aws s3 ls s3://$B/quarantine/ --recursive …
```
- `--query Count` — Extracts just the count number from the JSON response
- `aws s3 ls s3://$B/quarantine/ --recursive` — Lists all files in the `quarantine/` folder of your S3 bucket

**What is the quarantine folder?**
When an event fails validation but is not retryable (e.g., bad schema), it's saved to `s3://<bucket>/quarantine/schema/<event_id>.json` and given an R-INVALID decision. It's kept for 30 days for investigation.

**Expected:** `10 · 8 · quarantine/schema/evt-…-01.json`

**Step 6: Read one decision record from S3**
```bash
sleep 60; aws s3 ls s3://$B/decisions/ --recursive …
aws s3 cp s3://$B/<key> - | gunzip | head -1
```
- `aws s3 ls s3://$B/decisions/ --recursive` — Lists all decision files in S3
- `aws s3 cp s3://$B/<key> -` — Downloads a file and prints it to screen (`-` means stdout)
- `gunzip` — Decompresses (Firehose compresses files with gzip)
- `head -1` — Shows only the first line (one JSON decision record)

**What you should see:** A JSON object with `rules_sha256`, `ref_data_sha256`, `code_version` — proving determinism. No passenger names or amounts.

---

## Slide 24 - Lab 3: Checkpoint Before Part 4

**You're ready if:**
- `run_tests.py`: decide 24/24, decider 18/18
- `CODE_VERSION` on the Lambda = your pushed commit hash
- `check_decisions.py`: 13/13 ALL AS EXPECTED
- `check_logs.py`: v1.2, CONFORMANT
- Inbox: 4 | IDEM: 10 | TICKETS: 8 | 1 quarantined | a decision record with pins visible

**Common mistakes:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `replay: got nothing yet` | 5b reads before validating, or skips hash check | Same `event_id` + same hash = `duplicate_skipped` |
| `conflict: got APPROVE R-SAVER` | Not comparing `payload_sha256` | A changed fare is a conflict, not a new event |
| `late 02: got R-SAVER` | R-STALE check missing or in wrong order | R-STALE must be checked first, before state rules |
| `AccessDenied on TransactWriteItems` | IAM policy in template is wrong | TransactWrite needs Put/Update/ConditionCheckItem on each table |

---

## Slide 25 - Part 4: The Trail (Intro)

**The scenario for this part:**
A cancellation event arrives, but when the system tries to look up the booking (step 5d — load reference data), the booking doesn't exist in the database. Why? Because the **PSS** (Passenger Service System — the airline's main booking management software) hasn't synced the booking record yet. It could be a few minutes late.

This is a temporary problem — the booking will probably appear soon. So the system retries. After 5 failed attempts, the message is moved to the **DLQ**.

**What is a DLQ (Dead-Letter Queue)?**
"Dead Letter" is an old postal term for a letter that couldn't be delivered and couldn't be returned — so it was set aside in a special pile for investigation.

In AWS SQS, the DLQ is exactly that: a separate "failure pile" queue. When a message fails processing more than the allowed number of times (here: 5), SQS automatically moves it from the main queue to the DLQ. The message is NOT deleted — it sits in the DLQ until an engineer manually reads it, fixes the root cause, and decides whether to replay it.

**What is "redrive"?**
Redrive means: take messages from the DLQ and push them back into the main queue to be processed again. You do this after fixing the underlying problem (e.g., the booking system is now back online).

**Part 4 covers:**
- A standard for what your logs must answer about any dead-lettered message
- When to retry a failure vs when to make a decision immediately
- CloudWatch Alarms that automatically notify the operations team when things go wrong
- Demo 3 (instructor shows it live), Labs 4 and 5

---

## Slide 26 - Concept 8: The Dead-Letter Trail

**The goal:** When a message ends up in the DLQ, an on-call engineer must be able to answer 7 specific questions about what happened — using **only the logs**, without opening or reading the message itself.

**Why not open the message?**
The message body may contain sensitive information (passenger data, fare amounts). Also, the message might have already been redriven (replayed) or expired — it may not even be there anymore. The logs are always available and always safe to read.

**What is CloudWatch Logs Insights?**
Every time Lambda runs, it writes log lines to **CloudWatch Logs**. CloudWatch Logs Insights is a search tool built into AWS that lets you query those logs — similar to running a database query. You write a filter (like "find all log lines where `correlation_id = jr22-d7-002-PZN002`") and it searches across millions of log lines in seconds.

**What is a "log group"?**
A log group is a container that holds all the logs from one source. Each Lambda function has its own log group. The DLQ watcher script also writes to its own log group. The dead-letter trail spans BOTH groups.

---

**The 7 questions your logs must answer — with real examples:**

**Question 1 — Which event is this? (Identity)**
- Log fields used: `correlation_id` and `message_id`
- `correlation_id` = `jr22-d7-002-PZN002` — a human-readable ID combining run name and event code
- `message_id` = `5d4bec0f-...` — SQS's internal ID for the specific message in the queue
- Together, these uniquely identify both what the event is AND which physical message it was

**Question 2 — How many times did it try? (Attempts)**
- Each attempt logs a line with `attempt: 1`, `attempt: 2`, etc.
- Here, all 5 attempts are visible in the logs: 1, 2, 3, 4, 5

**Question 3 — Why did it fail? (Failure reason)**
- Log field: `error_code`
- Example: `booking_not_found` — appears on all 5 attempts
- This is a category code, not the raw exception — so the message body is never needed

**Question 4 — What type of error, and at which part of the system? (Error classification)**
- Log fields: `error_type` and `boundary`
- `error_type` = `BookingNotFound` — the Python exception class name
- `boundary` = `sqs(refund_events)->refund-decider` — describes the path: "this error happened in the refund-decider Lambda when it was reading from the refund_events SQS queue"
- **What is `boundary`?** It's a log field that describes WHERE in the system the error occurred — which service was calling which other service. Like saying "the error happened at the border between the queue and the Lambda."

**Question 5 — Which service and which code version caused this? (Accountability)**
- Log fields: `service` and `code_version`
- `service` = `accelya-m7-jr18-refund-decider` — the full name of the Lambda function
- `code_version` = `b130926` — the exact Git commit hash. You can look up this commit to see exactly what code was running when it failed.

**Question 6 — When did the journey start and when did it give up? (Timeline)**
- First attempt timestamp (from first `event.retrying` log line): `11:25:11Z`
- `event.dead_lettering` timestamp (logged on the 5th failed attempt): `11:27:11Z`
- Note: `event.dead_lettering` means "attempt 5 failed and the message will now be moved to the DLQ." The message hasn't moved yet — it just means Lambda gave up on this attempt.

**Question 7 — When did the message actually appear in the DLQ? (Confirmation)**
- Log field: `dlq.observed` — from the separate DLQ watcher script (`dlq_watch.py`)
- Timestamp: `11:27:41Z` — 30 seconds after the 5th attempt failed
- This is logged by a separate process that polls the DLQ, not by the Lambda itself

**The difference: "failed" vs "moved to DLQ":**
- `event.dead_lettering` (at 11:27:11): "Lambda gave up — attempt 5 failed." The message is still in the main queue at this moment.
- `dlq.observed` (at 11:27:41): "The DLQ watcher saw this message appear in the DLQ." SQS moved it about 30 seconds after the final failure.

---

**Key logging rules:**
- Never log the message body, passenger names, or fare amounts — identifiers and counts only
- Each failed attempt writes one `ERROR` log line with `event.retrying`
- The 5th attempt writes `event.dead_lettering` (not `event.retrying`)
- The DLQ watcher script writes `dlq.observed` as a separate log line in its own log group

**Why v1.2 of the logging contract?**
The previous version (v1.1) had no `code_version` field. Without it, Question 5 (which code caused the failure?) couldn't be answered from logs alone. Version 1.2 adds `code_version` as a required field — now every log line includes the Git commit hash.

**"Why logs alone":**
The message body may be gone (expired, redriven) or contain PII you must not read. Logs are always available, always safe, and permanently searchable. If the trail requires opening the message, the logging design has failed — the 7 questions must be answerable from logs only.

**"One ERROR line per attempt":**
Each failed attempt writes exactly one `ERROR` log line tagged `event.retrying`, carrying `attempt`, `error_code`, `error_type`, and `boundary`. The 5th and final attempt writes `event.dead_lettering` instead. One line per attempt keeps the trail clean and countable — no noise, no duplicates.

**"Contract v1.2":**
The logging contract is a formal agreement on which fields every log line must contain. Version 1.2 added `code_version` as a required field, making Question 5 (which code version caused this?) answerable from logs alone. Any log line missing a required field is non-conformant and fails the `check_logs.py` check.

**"Failed ≠ moved":**
`event.dead_lettering` (logged by Lambda at attempt 5) means Lambda gave up — but the message is still in the main SQS queue at that moment. `dlq.observed` (logged by `dlq_watch.py` ~30 seconds later) means SQS physically moved the message into the DLQ. These are two separate events, two separate log lines, two separate timestamps.

**"Your query":**
In Lab 4, you write a CloudWatch Logs Insights query that spans both log groups (Lambda + DLQ watcher) and returns only the specific fields needed to answer all 7 questions — no raw message content, no `@message`. The `trail.py` script grades your query: it must score 7/7 using logs alone.

---

## Slide 27 - Concept 9: What to Retry, What to Decide

**The key question for every failure:** "If we try again, will it succeed this time?"

If the answer is YES (maybe) → retry. If the answer is NO (the data itself is broken) → don't retry, make a decision immediately and save the bad data for investigation.

---

**Category 1 — Retryable failures (the problem is external, not the data itself):**

These failures happen because of a temporary problem outside the event's data — the booking system is slow, two Lambdas collided, or new code was deployed while old messages were still in the queue. The data is fine; conditions just weren't right at that moment.

| Failure | What it means in plain English | What happens |
|---|---|---|
| `booking_not_found` | We looked up the booking for this ticket, but the booking database (PSS) hasn't synced it yet. Wait and try again. | SQS retries → 5 attempts → DLQ |
| `schema_version not accepted` | The event was created by an older version of the system using a different data format. This happened because code was deployed mid-flight. After the fix, old events in the DLQ can be replayed. | SQS retries → DLQ → manual redrive after deploy |
| `commit_conflict` | Two Lambdas processed events for the same ticket at exactly the same time. One "won" and updated the ticket. The other got rejected by optimistic locking. It just needs to re-read the ticket and try again. | SQS retries → succeeds on retry |
| `unexpected` | An unknown exception occurred (maybe a network blip, a timeout, or a bug not yet categorized). Always retry — never silently swallow an unknown error. | SQS retries → DLQ → engineer reads and investigates |

**Category 2 — Non-retryable failures (the data itself is the problem):**

These failures happen because the event's content is fundamentally broken. No matter how many times you retry, the same broken data will fail the same way. Retrying only wastes time and fills the DLQ with junk.

| Failure | What it means in plain English | What happens |
|---|---|---|
| `not JSON / not an object` | The message content isn't even valid JSON — it can't be parsed at all. There's no `event_id` to identify it, so idempotency is impossible. | Log a WARNING, delete the message silently |
| `fails the schema` | The event parsed successfully as JSON, but it's missing required fields (like `ticket_number`) or has wrong types. The contract says this event is invalid. | Decision: `REJECT R-INVALID`. Save the raw event to `s3://<bucket>/quarantine/schema/<event_id>.json` for 30 days. A human can inspect it. |

**What is the `quarantine/` folder in S3?**
It's a special folder in the S3 bucket where bad-data events are stored. Even though the event was rejected (R-INVALID), keeping it for 30 days lets engineers investigate: Was the sender sending wrong data? Was there a bug in the publisher? The event is "quarantined" — isolated from normal decisions but not deleted immediately.

**Simple rule of thumb — Ask: "Can a retry fix this?"**
- **YES** → raise an exception (Python `raise`), let SQS handle retries, let the DLQ hold it after 5 failures
- **NO** → make a decision (R-INVALID or applicable rule), save to quarantine if needed, let a human read it

**What is `commit_conflict`?**
A commit conflict happens when two Lambda instances try to update the same ticket record at exactly the same time. The first one succeeds; the second one fails because the version number already changed (optimistic locking). This is a temporary collision — not a data problem. The fix is simply to re-read the ticket and retry the transaction. SQS handles this retry automatically.

**What is `PSS` (Passenger Service System)?**
The PSS is the airline's core booking management software — the system that holds the authoritative record of every booking (PNR, ticket, passenger, fare). When the decider loads booking data in step 5d, it fetches it from the PSS. If the PSS is slow to sync a new booking, the decider gets `booking_not_found` and retries.

**What is `error_code`?**
Every `ERROR` log line has an `error_code` field — a short category label for the type of failure. It's the answer to Question 3 in the dead-letter trail ("why did it fail?"). Values: `booking_not_found`, `version`, `commit_conflict`, `unexpected`.

**"Our poison":**
A poison event is one injected deliberately with a booking reference that doesn't exist — so it will always fail with `booking_not_found`. Used in Demo 3 and Lab 4 to prove the full DLQ trail works end-to-end. It fails all 5 attempts and lands in the DLQ on purpose.

**"The API bypass":**
In the test scripts, 10 events are sent through API Gateway (the normal path) and the remaining events are injected directly into the SQS queue — bypassing the API. This lets the test cover scenarios (like a poison event) without needing a valid API request, and proves the decider handles both entry points correctly.

**"error_code is the category":**
`error_code` is a short, fixed label (e.g., `booking_not_found`, `commit_conflict`) — not the raw Python exception message. Using a category code means the DLQ trail answers "why did it fail?" without revealing any message content or internal stack trace.

**"Unexpected = retried":**
Any exception that doesn't match a known category is logged as `error_code: unexpected` and always retried. The rule is: never silently swallow an unknown error. If it's unknown, it goes to the DLQ after 5 attempts so an engineer can investigate — it is never quietly discarded.

---

## Slide 28 - Concept 10: Alarms to Ops-Alerts

**What is a CloudWatch Alarm?**
Think of a CloudWatch Alarm like a smoke detector in a building. It constantly watches a measurement (a **metric** — like how many messages are in the DLQ). When the measurement crosses a danger level (a **threshold**), the alarm fires and sends a notification to the right people.

Just like a smoke detector goes from "OK" (green light) to "ALARM" (beeping, red light) — CloudWatch alarms transition between `OK` and `ALARM` states.

**What is a Metric?**
A metric is a number that AWS measures automatically over time. Examples: "how many messages are sitting in the SQS queue right now?", "how old is the oldest message in the queue?". AWS reports these numbers once per minute.

**What is a Threshold?**
The danger level. If the metric goes above the threshold for the specified time, the alarm fires. Example: "if more than 0 messages are in the DLQ for more than 1 minute, alert us."

---

**Three alarms set up in `day7/template.yaml`, explained simply:**

**Alarm 1 — `dlq-not-empty`:**
- Watches: how many messages are in the **DLQ** (the failure pile)
- Fires when: there is even 1 message in the DLQ, for 1 minute straight
- What it means: at least one cancellation event failed 5 times and gave up. Something needs attention.
- Action: Read the **Runbook H4** (a step-by-step guide for this scenario). Investigate, fix the problem, then manually redrive the message.

**Alarm 2 — `queue-depth`:**
- Watches: how many messages are waiting in the **main SQS queue** (the normal processing queue)
- Fires when: more than 50 messages pile up for 3 minutes straight
- What it means: the Lambda decider is processing too slowly, is stuck, or has stopped entirely. Events are building up faster than they're being processed.
- Real-world analogy: 50 customers piling up at a checkout counter that's supposed to be moving quickly.

**Alarm 3 — `oldest-message-age`:**
- Watches: how long the **oldest message** in the main queue has been waiting
- Fires when: the oldest message is more than 300 seconds (5 minutes) old
- What it means: one specific PNR group is stuck. Because FIFO processes one PNR's events in order, if one event in that group is stuck (e.g., repeatedly failing), all later events for that same PNR are blocked behind it — like a traffic jam where one broken-down car blocks the whole lane.

---

**How the alert reaches the ops team:**

1. The alarm fires → CloudWatch publishes a message to the **SNS ops-alerts topic**
2. The ops team's email inbox is subscribed to that SNS topic
3. The inbox receives a notification like: `dlq-not-empty: OK -> ALARM`
4. An engineer reads it, opens the DLQ trail, investigates

**What is `ops-alerts`?**
It's an SNS topic that acts as an emergency broadcast channel for the operations team. Only alarms and critical system events publish to it.

**What is `OK → ALARM`?**
This is the state transition — the alarm went from "everything is fine" (OK) to "something is wrong" (ALARM). The notification text literally says `dlq-not-empty: OK -> ALARM`.

---

**Key technical details explained:**

**`TreatMissingData: notBreaching`:**
Imagine the DLQ is completely empty and no metrics have been reported for the last few minutes (because SQS doesn't report data points for empty queues). Should this be treated as an alarm? No — an empty queue is healthy. Setting `TreatMissingData: notBreaching` tells CloudWatch: "If there's no data, assume things are fine."

**`ApproximateNumberOfMessagesVisible`:**
The word "Approximate" is important. SQS uses a distributed system internally, and counting exact messages takes a moment. This metric gives you a very close number, but it might be off by 1 or 2 occasionally. It's accurate enough for alarming.

**What is SSE (Server-Side Encryption)?**
SSE means data is encrypted automatically by AWS before it's stored or transmitted. Here it refers to SNS topic encryption. If a topic is encrypted with the default AWS-managed key (`aws/sns`), CloudWatch cannot publish to it (a known AWS limitation). The `ops-alerts` topic avoids this by not using that specific key.

**`ApproximateNumberOfMessagesVisible`:**
The SQS metric that counts how many messages are currently visible in the queue (waiting to be picked up). The word "Approximate" reflects that SQS is distributed — the count is very close but may occasionally be off by 1 or 2. It is accurate enough for alarming purposes.

**Why no automatic redrive?**
Automatically replaying failed messages sounds convenient, but it's dangerous: if the booking system is still down, the messages would fail again, go back to the DLQ, get automatically replayed... and loop forever. The correct process (Runbook H4) is: a human reads the DLQ trail → understands the root cause → fixes it → then manually redrives the messages.

**"A DLQ alarm, not a DLQ job":**
The alarm only watches and notifies — it does not automatically process or redrive messages. A human must act. Automating the redrive would create a retry loop if the root cause isn't fixed first.

**"`TreatMissingData: notBreaching`":**
When the DLQ is empty, SQS reports no data points at all. Without this setting, CloudWatch would treat the silence as suspicious and could flip to ALARM. Setting it to `notBreaching` tells CloudWatch: no data = queue is empty = all is fine.

**"ops-alerts has no SSE":**
If the `ops-alerts` SNS topic used the default AWS-managed encryption key (`aws/sns`), CloudWatch would not have permission to publish alarm notifications to it. So `ops-alerts` is configured without that key — allowing CloudWatch to publish freely.

**"Thresholds mean something":**
Each threshold is a deliberate business decision, not a guess. DLQ > 0 = any failure is unacceptable. Queue depth > 50 = processing is falling behind. Oldest message > 300 seconds = a PNR group is stuck. Setting thresholds too high means real problems go unnoticed; too low means alert fatigue.

**"Minutes, not seconds":**
CloudWatch evaluates alarm conditions in 1-minute periods, not in real time. The `dlq-not-empty` alarm fires after 1 consecutive minute above threshold; `queue-depth` after 3 minutes. This prevents a brief spike from triggering a false alarm, but it also means there is a short delay between the problem occurring and the ops team being paged.

---

## Slide 29 - Demo 3: A Poison Event — DLQ, the Page, Then the Trail

**A "poison" event is one that will always fail** (the booking doesn't exist). It's injected on purpose to demonstrate the full failure trail.

**Step 1: Publish with poison flag**
```bash
python3 day7/scripts/publish_events.py --run $L-d7-002 --poison
```
- `--poison` — Includes one event whose booking reference doesn't exist
- `cid` = `$L-d7-002-PZN002` — This will be the correlation_id of the poison event

**Step 2: Watch the DLQ**
```bash
python3 day7/scripts/dlq_watch.py $L-d7-002
```
- Polls the DLQ and logs `dlq.observed` when the poison message first appears
- Does NOT read the message body

**Expected:** `first observed in DLQ <timestamp> · message_id · from …refund-events.fifo`

**Step 3: Check the alarm**
```bash
aws cloudwatch describe-alarms --alarm-names $ALARM …
python3 day7/scripts/inbox.py $OPS
```
**Expected in ops inbox:** `dlq-not-empty: OK -> ALARM`

**Step 4: Run the trail**
```bash
python3 day7/scripts/trail.py $L-d7-002-PZN002
```
- Takes the `correlation_id` and queries CloudWatch Logs Insights across both log groups
- Grades the results: does the query answer all 7 questions?

**Expected:** `5 attempts + dlq.observed · 7/7, logs only`

**Step 5: Explain "failed ≠ moved"**
- `event.dead_lettering` — logged by the Lambda at attempt 5: "this attempt failed"
- `dlq.observed` — logged by `dlq_watch.py`: "message first seen in the DLQ"
- Same `message_id`, but two different log groups, two different times

**Step 6: Check all stories**
```bash
python3 day7/scripts/lambda_logs.py 20 | python3 day7/scripts/check_decisions.py $L-d7-002
```
**Expected:** `14/14 · poison: dead_lettering after [1..5]`

---

## Slide 30 - Lab 4: The Dead-Letter Trail

**Your mission:**

1. Publish run `d7-002` with `--poison`. Run `dlq_watch.py` to log `dlq.observed`.
2. Use AI assistant (Prompt Part C) to write a CloudWatch Logs Insights query that spans both log groups and answers all 7 questions.
3. Wait up to 8 minutes for the DLQ alarm to fire.
4. Run `trail.py` to grade your query at **7/7**. Confirm `check_decisions` shows **14/14**.
5. Commit and push.

**Stretch goal:** Modify your query to find ALL messages that dead-lettered in the last hour, grouped by `error_code`.

**Time:** 25 minutes | **Who:** Pairs, standard sandbox

---

## Slide 31 - Lab 4: Step-by-Step Playbook

**Step 1: Publish with poison**
```bash
python3 day7/scripts/publish_events.py --run $L-d7-002 --poison
```
**Expected:** `poison: evt-PZN002-01 · cid $L-d7-002-PZN002`

**Step 2: Watch the DLQ**
```bash
python3 day7/scripts/dlq_watch.py $L-d7-002
```
**Expected:** ~3 minutes wait, then: `first observed in DLQ · message_id · body not read`

**Step 3: Wait for alarm (while writing your query)**
```bash
# Write your query in: day7/queries/dead_letter_trail.query
for i in $(seq 1 16); do aws cloudwatch describe-alarms --alarm-names $ALARM …; done
python3 day7/scripts/inbox.py $OPS
```
- `seq 1 16` — Loops 16 times, polling the alarm every ~30 seconds (~8 minutes total)

**Expected:** Alarm state changes to `ALARM` · ops inbox shows `dlq-not-empty: OK -> ALARM`

**Step 4: Grade your query**
```bash
python3 day7/scripts/trail.py $L-d7-002-PZN002
```
**Expected:** `5 attempts + dlq.observed · 7/7`

**Step 5: Check all decisions and push**
```bash
python3 day7/scripts/lambda_logs.py 20 | python3 day7/scripts/check_decisions.py $L-d7-002
git add day7 && git commit -m "m7 lab4: …" && git push
```
**Expected:** `14/14 ALL AS EXPECTED`

---

## Slide 32 - Lab 4: Checkpoint Before Lab 5

**You're ready if:**
- `dlq_watch.py`: shows `first observed in DLQ`, your `message_id` and `cid`, body NOT read
- `trail.py`: 5 attempts + `dlq.observed`, from logs alone, **7/7**
- Alarm `dlq-not-empty` is in ALARM state; ops inbox shows `OK -> ALARM`
- `check_decisions.py`: **14/14**, poison dead-lettered after attempts 1–5
- Pushed: `m7 lab4: <you> dead-letter trail 7/7`

**Common mistakes:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `trail: receive count 1..5 ✗` | Query filter drops some message types | Your filter pattern excludes certain event log types |
| `trail: from logs alone ✗` | Query returns `@message` (raw log line) | List only the specific fields; return nothing else |
| `0 rows` | Wrong `cid` or time window too short | Use `trail.py <cid> 120` to extend the window to 120 minutes |
| `trail: first observed in DLQ ✗` | `dlq.observed` row missing | Run `dlq_watch.py` first; ensure it logs `dlq.observed` |

---

## Slide 33 - Lab 5: Review, Then Clean Up

**Your mission:**

1. Copy `day7/reviews/m7-review.template.md` to `m7-review-<you>.md`
2. Review a neighbour's branch: their `decide.py`, `handler.py`, the Logs Insights query, and Lab 3/4 evidence. Score 1–5 with evidence.
3. Check logging-contract v1.2 conformance — mandatory line. Give one verdict and name the most important fix needed.
4. Run the cleanup script and push.

**Cleanup command:**
```bash
bash day7/scripts/cleanup_day7.sh $L
```

**What this does:**
- Empties the S3 bucket (removes all files)
- Deletes the entire CloudFormation stack (`accelya-m7-<id>`)
- When the stack is deleted, ALL resources are deleted: DynamoDB tables, Lambda, SQS queues, SNS topics, Firehose streams, API Gateway, CloudWatch Alarms
- The "left-overs check" at the end should print nothing — meaning everything is cleaned up

**Why clean up?**
AWS sandbox environments have resource limits and cost money. Cleaning up after each day ensures you stay within limits and don't incur extra charges.

**Stretch goal:** Their handler passes 18/18. Find a crash point in the code that the tests don't cover — a scenario where the system could behave unexpectedly.

**Time:** 10 minutes | **You ship:** `day7/reviews/m7-review-<you>.md` pushed, cleanup clean

---

## Slide 34 - Review: Anti-Patterns (Five Things We'll Catch)

**What is an Anti-Pattern?**
An anti-pattern is a solution that looks like a good idea at first glance, but actually causes serious problems. These are mistakes commonly made by developers who are new to distributed systems. The slide lists five anti-patterns that the instructor will check for in code reviews.

---

**Anti-Pattern 01 — Recomputing the Decision on Retry**

**What it looks like:** When an event arrives a second time (retry or replay), the developer calls `decide()` again to "play it safe and get a fresh result."

**Why it goes wrong:** The event data or reference data might have changed slightly between the first and second run. Example: the booking record was updated, the policy thresholds changed, or a different version of the rules is now deployed. Running `decide()` again could produce a different result — APPROVE the first time, REJECT the second time. Now you have two conflicting decisions for the same event.

**The rule:** Once a decision is stored in the idempotency table, it IS the decision — forever. On retry, re-publish (re-emit) the already-stored decision. Never recalculate.

---

**Anti-Pattern 02 — Two Separate Database Writes Without a Transaction**

**What it looks like:** The developer writes two separate lines of code:
```
Step 1: Save decision to idempotency table
Step 2: Update ticket state in tickets table
```

**Why it goes wrong:** If the Lambda crashes or times out between Step 1 and Step 2, the idempotency table has the decision saved but the ticket state was never updated. Now the system "thinks" this event is done (because it's in the idempotency table), but the ticket is still in its old state — it's corrupted. And since the idempotency check will skip this event on the next retry, the corruption can never be fixed automatically.

**The rule:** Always use one `transact_write_items` call that wraps BOTH writes together. If either write fails, both are cancelled — leaving the system in a clean state to retry safely.

---

**Anti-Pattern 03 — Using the Current Time (`now()`) in the Decision**

**What it looks like:** The developer writes code like `datetime.now()` to check "is this event too old?" or "how long ago did this cancellation happen?"

**Why it goes wrong:** The current time when Lambda runs today is different from the current time when you replay the same event next month. So the same event would get a different decision depending on when it's processed — the system is not **deterministic** (not replayable). Also, if two Lambdas process the same event at slightly different times, they might get different decisions.

**The rule:** Always use the `cancellation_timestamp` field from the event data itself — it records when the passenger actually cancelled. This value never changes, so the decision is always the same regardless of when you process it. If two events have the same timestamp, use `event_id` as a tiebreaker (alphabetical order).

---

**Anti-Pattern 04 — Retrying Data That Is Fundamentally Broken**

**What it looks like:** An event fails the schema validation (e.g., missing a required field like `ticket_number`). The developer's code raises an exception. SQS catches the exception and retries the event. This happens 5 times. The event fills up the DLQ.

**Why it goes wrong:** Retrying a broken event 5 times is wasteful. The data was wrong on attempt 1 and it's still wrong on attempt 5. Each retry wastes Lambda execution time and fills the DLQ with junk that an engineer then has to investigate. The DLQ was meant for real infrastructure problems (like a down booking system), not for permanently bad data.

**The rule:** If the data itself is the problem (bad schema, unrecognizable fields), make a decision immediately: `REJECT R-INVALID`. Save the raw event to the quarantine folder in S3 for 30 days. A human can inspect the quarantine folder to understand why bad data was sent.

---

**Anti-Pattern 05 — Building a Trail That Requires Reading the Message Body**

**What it looks like:** When investigating a DLQ message, the on-call engineer opens the actual message in the DLQ to read its contents — the ticket number, fare amount, passenger name — to understand what happened.

**Why it goes wrong:** The message body may contain sensitive data (passenger PII, fare amounts). It may also no longer be there — the message might have expired or been redriven before the engineer looks. And if reading the body is required to understand the failure, it means the logs are insufficient — a gap in observability.

**The rule:** Every failure must leave enough information in the logs (using the 7-question dead-letter trail standard) so the on-call engineer can fully understand the failure, identify the root cause, and decide whether to redrive — without ever needing to open the message body.

---

## Slide 35 - Review: Before You Leave the Room

**Final checklist before ending the day:**

```bash
python3 day7/tests/run_tests.py | tail -1
# Expected: Day 7: decide 24/24, decider 18/18 -> READY TO DEPLOY

bash day7/scripts/cleanup_day7.sh $L
# Expected: Left-overs check (should print nothing): Done.

git status
# Expected: nothing unpushed
```

- `tail -1` — Shows only the last line of the test output (the summary)
- `git status` — Shows any files that haven't been committed yet

**What the cleanup deletes:**
- S3 bucket contents
- DynamoDB tables (`IDEM` and `TICKETS`)
- SNS topics (`OPS` and `INBOX`)
- SQS queues (`Q` and `DLQ`)
- API Gateway
- Kinesis Firehose streams (events stream and decisions stream)
- Lambda function
- CloudWatch Alarms
- IAM roles (created by CloudFormation, deleted with the stack)

**Deliverables for today:**
- Lab 1: Pattern choice with 6 scored rows, pushed
- Lab 2: `decide 24/24`
- Lab 3: `decider 18/18`, 13/13 stories, CONFORMANT
- Lab 4: Trail 7/7 with your query, `OK -> ALARM`
- Lab 5: Review pushed, cleanup clean, sandbox ended

---

## Slide 36 - Day 7 → Day 8

**What comes next — Day 8:**

Day 8 adds an AI model (SageMaker Serverless) into step 5e of the decider you built today.

**Three things Day 8 adds:**

| What | Description |
|---|---|
| A risk score in 5e | The model returns a risk score. If high risk → MANUAL_REVIEW R-RISK. The model version is pinned in the decision record. |
| Fallback for timeouts | 5-second timeout; if the endpoint is down → MANUAL_REVIEW R-NOMODEL. Never a guess. |
| A metric from the log line | EMF (Embedded Metric Format) per recommendation class — no extra AWS API calls needed; a contract decision first. |

**What is SageMaker Serverless?**
Amazon SageMaker is AWS's machine learning platform. A "Serverless" endpoint runs your model on-demand — you don't pay when it's idle, and you don't manage servers.

**What is EMF (Embedded Metric Format)?**
A way to embed custom metrics directly in your CloudWatch log lines. Instead of calling `PutMetricData` (a separate API call), you format your log line in a special JSON structure and CloudWatch automatically extracts the metric.

**Day 8 input:** Today's `decide.py` and `handler.py` from your `day7` branch. The AWS stack doesn't need to survive — Day 8 redeploys fresh.

---

## Slide 37 - Day 7: Wrapped

**Summary of what you accomplished today:**

**You Chose:**
A Direct Consumer over an Orchestrator — based on 6 scored facts, not personal preference. The deciding fact: FIFO order is preserved only in Option A.

**You Built:**
- A pure `decide()` function: 24/24 test cases passing
- An idempotent `handler.py`: 18/18 test cases passing
- 13 real stories processed correctly through live AWS

**You Traced:**
- A dead-letter trail from CloudWatch Logs Insights alone — 7/7 questions answered
- An alarm that paged the ops inbox: `OK → ALARM`

**Core principle of Day 7:**
_"Decide once. Trace every failure."_
- Every event gets exactly one stored decision — duplicates are skipped, conflicts are flagged, crashes are recovered
- Every failure leaves enough information in logs for an engineer to understand what happened without touching the original message

---

## Key Terms Glossary

| Term | Simple Explanation |
|------|-------------------|
| **PNR** | Passenger Name Record — the booking reference (e.g., QX1234) |
| **SQS** | Simple Queue Service — AWS mailbox for messages; processes them in order |
| **FIFO** | First In, First Out — messages processed in arrival order |
| **DLQ** | Dead-Letter Queue — where messages go after failing too many times |
| **DynamoDB** | AWS's fast NoSQL database, used here for idempotency and ticket state |
| **Lambda** | AWS serverless function — runs your Python code without managing servers |
| **SAM** | Serverless Application Model — AWS tool to deploy Lambda + related resources |
| **CloudFormation** | AWS infrastructure-as-code — creates all resources from a YAML file |
| **IAM** | Identity and Access Management — controls who can do what in AWS |
| **SNS** | Simple Notification Service — broadcasts messages to subscribers |
| **Firehose** | Kinesis Data Firehose — streams data automatically into S3 |
| **S3** | Simple Storage Service — AWS file storage (like a cloud hard drive) |
| **CloudWatch** | AWS monitoring service — logs, metrics, alarms, Logs Insights |
| **Logs Insights** | CloudWatch's log query tool — search logs like a database |
| **Idempotency** | Same operation many times = same result as once |
| **event_id** | Unique ID for each cancellation event |
| **correlation_id** | Tracking ID connecting all log entries for one event |
| **payload hash** | SHA-256 fingerprint of the event data — detects changed content |
| **Optimistic locking** | Read version, write only if version unchanged — no blocking |
| **Decimal** | Python type for exact money math (no float rounding errors) |
| **ROUND_HALF_UP** | Rounding rule: .5 rounds up always |
| **code_version** | Git commit hash — identifies exactly which code version ran |
| **R-STALE** | Reject rule for late-arriving events |
| **R-INVALID** | Reject rule for bad schema events (decided + quarantined) |
| **HITL** | Human-In-The-Loop — a human reviews before proceeding |
| **State Machine** | System with defined states and rules for moving between them |
| **Pure function** | No side effects; same inputs always give same output |
| **STS** | Security Token Service — AWS identity verification |
| **EMF** | Embedded Metric Format — metrics inside log lines |
| **SageMaker** | AWS machine learning platform |
| **PII** | Personally Identifiable Information — passenger names, emails, etc. — never logged |
| **ARN** | Amazon Resource Name — unique identifier for any AWS resource |
| **Git branch** | A personal copy of the codebase to work on independently |
