# DAY 1 - Module 1: Agentic Development Using AWS
### Topic: Agentic Engineering & AWS, by Doing
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Mon 23 Nov, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 1 is about:**

Day 1 is the very first day of a 10-day course on building AI-powered applications on AWS. The day covers three main activities:

1. **Deploy a real pipeline** — You deploy an actual working AWS system: an S3 bucket that triggers a Lambda function which writes logs to CloudWatch. You'll upload files and watch them get processed automatically.

2. **Work with an AI assistant** — You'll use an AI coding assistant (Devin or GitHub Copilot) to generate code and architecture designs, and learn that the quality of AI output depends entirely on the context you give it.

3. **Break IAM on purpose** — IAM (Identity and Access Management) is AWS's permission system. You'll intentionally make a permission fail, read the error, and fix it — because understanding WHY something fails is the best way to learn it.

**Key details on the slide:**
- **Region:** us-east-1 — the specific AWS data center region where all work happens today (Northern Virginia, USA)
- **4 demos · 4 labs** — 4 instructor demonstrations, 4 hands-on exercises
- **Mon 23 Nov, 09:30–13:30** — the scheduled time

---

## Slide 2 - How Today Works

**The learning method used throughout the course:**

Every topic follows the same three-step cycle:

**Step 1 — I Demo (5–15 min):**
The instructor builds something live on screen — including mistakes. You watch and ask questions but don't type anything yet.

**Step 2 — You Do (25–35 min):**
You repeat the exact same steps in YOUR AWS sandbox with YOUR learner ID. The playbook (step-by-step instructions) stays on screen. If stuck for 3 minutes, raise your hand.

**Step 3 — We Review (5 min):**
A checkpoint slide lists everything that should be true if you completed it correctly. One or two screens are shown on the projector for the whole room to compare.

---

## Slide 3 - By 13:30 You Will Be Able To

**Six things you'll accomplish by end of day:**

| # | Task | What it means in plain English |
|---|------|-------------------------------|
| 01 | Steer an AI assistant | Show why the same AI gives weak or strong code depending on the context (rules and background info) you provide it |
| 02 | Judge AI designs | Turn a business requirement into a prompt, get two architecture options from AWS Bedrock, and pick the better one with reasons |
| 03 | Name every hop | Answer the 6 service-boundary questions for any data flow between two AWS services |
| 04 | Deploy with SAM | Read a SAM template file, run `sam build` and `sam deploy`, and read the event trail when something goes wrong |
| 05 | Read a Lambda log | Look at CloudWatch logs and spot the cold start, memory usage, billed time, and correlation ID |
| 06 | Reason about IAM | Understand why `sts:AssumeRole` succeeded, failed, then succeeded again — and explain exactly why |

---

## Slide 4 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity | What's covered |
|------|----------|---------------|
| 09:30 | Quick-start | Sandbox keys, clone repo, your branch, environment check |
| 09:50 | Part 1: Agentic Engineering | Demo 1 (same prompt, two contexts), workload patterns, six questions, Demo 2, Lab 1 |
| 10:45 | Part 2: AWS in 60 Minutes | Standard sandbox, SAM anatomy, Demo 3, Lab 2 |
| 11:45 | Break | 15 minutes |
| 12:00 | Part 3: IAM by Breaking It | Identity vs trust, Demo 4, Lab 3 |
| 13:00 | Part 4: Review and Cleanup | Anti-patterns, push branch, cleanup, feedback |

---

## Slide 5 - Lab 0: Quick-Start (6 Checks)

**This is the setup lab** — get your environment ready before any real work starts.

---

### Step 1: Configure the AI AWS sandbox

```bash
aws configure --profile accelya-ai
# key, secret, us-east-1
aws configure set aws_session_token <TOKEN> --profile accelya-ai
```

**What this does:**
- `aws configure --profile accelya-ai` — Sets up a named AWS login profile called `accelya-ai` using credentials from the Pluralsight AI sandbox
- `aws_session_token` — An extra temporary security token for this sandbox session (sandboxes have time-limited access)

**What is a "profile"?**
An AWS profile is a named set of login credentials stored on your computer. Think of it like having different keychains — one for each door you need to open. The `accelya-ai` keychain opens the AI sandbox.

**Expected:** `Profile accelya-ai works. Used for Lab 1 only (3-hour limit).`

**Note:** This AI sandbox has a **3-hour limit** — it's only for Lab 1. You'll switch to the standard sandbox later.

---

### Step 2: Clone the course repository

```bash
git clone https://github.com/jaisingh-builds/accelya-agentic-dev-nov26.git
cd accelya-agentic-dev-nov26
```

**What is "clone"?**
Cloning downloads the entire course codebase to your computer — all code files, tests, templates, and documentation. Like making a complete copy of a shared Google Drive folder onto your machine.

**Expected:** You see `AGENTS.md`, `docs/`, `glossary/`, `day1/` in the folder.

---

### Step 3: Set your ID and create your branch

```bash
source day1/scripts/env.sh priya
git checkout -b day1-$L
```

**What this does:**
- `source day1/scripts/env.sh priya` — Loads your personal environment variables. `priya` is an example — replace with YOUR learner ID. This sets:
  - `L` = your learner ID (lowercase)
  - `F` = your flags/settings
  - `B` = your S3 bucket name
  - `LG` = your CloudWatch log group name
- `git checkout -b day1-$L` — Creates a personal Git branch for today's work. `$L` is substituted with your ID automatically. Like making a personal copy of the shared document to work on.

**Expected:** `Sets profile, region, L, F, B, LG. Branch day1-priya.`

---

### Step 4: Install dependencies

```bash
python3 -m pip install -U -r requirements.txt
```

**What this does:**
- `pip` — Python's package installer (like an app store for Python tools)
- `install -U` — Install or update packages
- `-r requirements.txt` — Read the list of required packages from this file and install all of them

**Expected:** `boto3 1.34+ installed` — `boto3` is Python's AWS SDK (the library that lets Python talk to AWS).

---

### Step 5: Run the environment check

```bash
bash day1/scripts/verify_setup.sh
```

**Expected:** `All PASS for tools + accelya-ai`

This script verifies:
- Git is installed
- AWS CLI is configured correctly
- Python 3 is installed
- boto3 is installed
- The `accelya-ai` profile works

---

### Step 6: Open the repo

```bash
code .
```

**Expected:** `AI panel answers; AGENTS.md is visible in the tree`

Opens the codebase in VS Code or Devin IDE so you can see all files. The AI assistant panel should respond — confirming you can use the AI tools.

---

## Slide 6 - Part 1: Agentic Engineering, Shown Not Told

**Part 1 covers:**
- Demo 1: Same AI request, two different contexts (weak vs strong output)
- Three workload patterns used across the course
- The six service-boundary questions
- Demo 2 and Lab 1: turn a business requirement into two AI architecture options and pick one

---

## Slide 7 - Concept 1: Agentic ≠ Autocomplete

**What is "Agentic AI"?**
Agentic AI means an AI assistant that doesn't just complete your sentence — it can plan, write code, make decisions, and take actions. Like an assistant who doesn't just type what you say but does the actual work when given instructions.

**The core idea on this slide:** The AI writes the code. You (the human) stay the engineer — responsible for reviewing, deciding, and verifying it works.

**The 5-step workflow used for all 10 days:**

```
PROMPT → OPTIONS → REVIEW → BUILD → VALIDATE
```

| Step | What happens | Why it matters |
|------|-------------|---------------|
| 1. PROMPT | You write a business rule + attach AGENTS.md (context) + non-goals (what NOT to do) | Better context = better AI output |
| 2. OPTIONS | Ask the AI for 2+ design options, not just one | Comparing options forces you to think critically |
| 3. REVIEW | A human scores the output on 5 dimensions: Correctness, Security, Observability, Scalability, Cost | Pass bar: ≥12/15 and no dimension below 2. No review file = no merge. |
| 4. BUILD | AI drafts the code inside the chosen design | AI writes it, human reviews it |
| 5. VALIDATE | Deploy it, test it, read the logs in CloudWatch | Only works when CloudWatch proves it works |

**What is `AGENTS.md`?**
A special file in the repo that contains all the rules and context the AI should follow — like a briefing document for a new employee. It contains:
- Domain rules (airline vocabulary: `pnr`, `ticket_number`, `fare_class`)
- Coding rules (how to write code in this project)
- Logging rules (what must appear in every log line)
- IAM rules (how permissions must be scoped)

**What is the "HITL Review Gate"?**
HITL = Human-In-The-Loop. Before any code or design is merged into the project, a human must score it on 5 dimensions. Passing threshold: 12/15 total, and no single dimension can be 0 or 1. If the review file doesn't exist, the work isn't accepted.

**Key rules on the slide:**
- **Context beats cleverness** — The AI doesn't need to be smart; it needs to be told the rules
- **Always two options** — One answer is a guess; two answers let you compare and choose
- **Evidence over trust** — The AI says it works? Verify in CloudWatch logs first
- **Airline words only** — Never generic names like `order`, `user`, `item`

---

## Slide 8 - Demo 1: Same Prompt, Two Contexts

**What the instructor shows:**

The exact same question asked to the same AI model — but in two different contexts.

**Context 1 (No context):**
```
"Write a Lambda that counts rows in a CSV uploaded to raw/
in our S3 bucket. Include its IAM policy and log lines."
```
With NO AGENTS.md, NO glossary, NO coding rules.

**Expected weak output** (from `day1/demo/weak_ingest_example.py`):
- Generic names: uses `file`, `row`, `record` instead of `ticket_issue_file`, `pnr`
- Logs the entire file content or event — dangerous (may contain PII)
- Broad IAM: probably `s3:*` on `*` (all S3 actions on all resources — very unsafe)

**Context 2 (With AGENTS.md):**
Same prompt, but now `AGENTS.md` is attached. This file tells the AI:
- Use airline vocabulary: `pnr`, `ticket_number`, `airline_code`
- Log only structured JSON with `correlation_id`
- Never log file contents or PII
- IAM must be scoped to specific actions on specific resources

**Expected strong output:**
- Proper airline field names
- JSON structured log lines with `correlation_id`
- IAM scoped to `s3:GetObject` on `raw/*` only

**Both scored using `docs/HITL_REVIEW_TEMPLATE.md`** — the 5-dimension scorecard.

**The lesson:** *The AI didn't get smarter. The context did.* When you give an AI clear rules and domain knowledge, its output quality jumps dramatically — same model, same prompt, completely different result.

---

## Slide 9 - Concept 2: Three Workload Patterns

**Pre-read check questions (verify you did the reading):**
- What triggers a Lambda from S3? → An S3 Event Notification
- Where do its logs go? → CloudWatch Logs
- What does an IAM role give a Lambda? → Temporary credentials to call other AWS services

**Three patterns used in the course:**

| Pattern | What it is | Airline example | Days |
|---------|-----------|-----------------|------|
| **BATCH** | Process a group of files at once, in bulk | Daily CSV files with ticket sales data from airlines | Days 3–5 |
| **EVENT-DRIVEN** | Process one event as it arrives, in real time | Cancellation event arrives → refund decision made in seconds | Days 6–7 |
| **REAL-TIME INFERENCE** | Call an AI model to make a decision | Risk-score a refund decision before approving it | Day 8 |

**Real-world analogy:**
- **Batch** = A mailroom that processes all overnight letters at once in the morning
- **Event-Driven** = A doorbell camera — it reacts instantly when someone rings
- **Real-Time Inference** = A customs officer who checks each traveller as they pass through

---

## Slide 10 - The Six Service-Boundary Questions

**What is a "service boundary"?**
Every time data flows from one AWS service to another (e.g., S3 → Lambda), it crosses a "boundary" — the edge where one service ends and another begins. At each boundary, things can go wrong: permissions can be missing, data formats can mismatch, timeouts can occur.

**The six questions you MUST answer for every hop before writing any code:**

| # | Question | What it asks |
|---|----------|-------------|
| 1 | Push or pull? | Who starts the call — does the sender push the message, or does the receiver pull it? |
| 2 | Sync or async? | Does the caller wait for a response, or does it fire-and-forget? |
| 3 | What shape is the payload? | What does the data look like when it crosses the boundary? |
| 4 | Which role holds permission? | Who has permission to make this call? |
| 5 | What is the failure path? | What happens if the call fails? |
| 6 | What is the correlation ID? | How do you trace this specific event across logs? |

**Example worked out for today's hop: S3 → Lambda**

| Q# | Answer for S3 → Lambda | What it means |
|----|------------------------|---------------|
| 1 | **Push** — S3 calls Lambda automatically when a file is uploaded | Lambda doesn't ask; S3 invokes it |
| 2 | **Async** — S3 fires and forgets, doesn't wait for Lambda to finish | The upload completes; Lambda runs independently |
| 3 | S3 sends a JSON event with `Records[].s3.bucket.name` and `Records[].s3.object.key` | Lambda receives a JSON object describing which file was uploaded |
| 4 | S3 needs `lambda:InvokeFunction` permission on this Lambda. Lambda's role needs `s3:GetObject` on `raw/*` only | Two permissions: S3 calling Lambda, and Lambda reading S3 |
| 5 | Lambda retries the failed invocation 2 times, then drops the event (no destination configured today) | No dead-letter queue on Day 1 |
| 6 | Correlation ID comes from object metadata (`correlation-id` header) or Lambda creates one if missing | Every log line for this event carries the same correlation ID |

**Why this matters:** Before writing any code, you fill in this table for every hop. It forces you to think about failure, permissions, and tracing before you're surprised by them in production.

---

## Slide 11 - Demo 2: Two Architectures From Bedrock

**What is AWS Bedrock?**
Amazon Bedrock is AWS's service for calling large AI models (like Claude, Llama) via a simple API. It's how the course's AI assistant generates architecture designs.

**What the instructor shows:**

**Step 1 — Read the business requirement:**
`day1/prompts/m1-arch-options.md` — a one-line requirement like:
> "Finance sees ticket counts per airline within 5 minutes."

**Step 2 — Fill in the `<FILL>` markers:**
The prompt template has placeholder markers like `<FILL: input size>` that you fill in with real details:
- Input: ~2 MB files | 30 files per day
- Must do: keep the original file unchanged
- Must NOT do: log any PNRs (passenger data)

**Step 3 — Call Bedrock:**
```bash
python3 day1/scripts/arch_options.py --learner trainer
```
- This sends the filled-in prompt to AWS Bedrock
- `--learner trainer` — Uses the trainer's credentials/sandbox
- The script asks for TWO different architecture options

**What you get back:** Two complete architecture descriptions (Option A and Option B), each with a table answering the six boundary questions per hop.

**Step 4 — Challenge a hop:**
Pick one hop from each option and question whether the AI's answers are actually correct. Example: `"Lambda → DynamoDB: correlation ID?"` — does the AI's answer actually make sense?

**Expected:** At least one answer is vague or wrong. The AI filled in the table — but did it fill it in correctly?

**Step 5 — Decide and document:**
Write down which option you chose and WHY — pointing at specific hops in the six-question table.

**Step 6 — Commit:**
```bash
git add day1/outputs && git commit -m "m1: arch options + decision"
```
Save your prompt, the AI's answers, and your decision together — as evidence.

---

## Slide 12 - Lab 1: Your Mission

**Your mission:**

1. Fill every `<FILL>` marker in `day1/prompts/m1-arch-options.md` — in your own words
2. Run `python3 day1/scripts/arch_options.py --learner $L` once (uses the `accelya-ai` profile — the AI sandbox). Budget: 3 Bedrock calls total.
3. Pick one hop per option. Mark each of the six answers as `OK`, `VAGUE`, or `WRONG` with a one-line reason.
4. Score both options on the 5 HITL dimensions (Correctness, Security, Observability, Scalability, Cost). Pick one. Push.
5. Stretch: Ask Bedrock what happens if the same file arrives twice. Is its answer idempotent (safe to receive twice)?

**Who:** Pairs — newer person types, experienced person challenges the answers.

---

## Slide 13 - Lab 1: Step-by-Step Playbook

**Step 1 — Fill the prompt:**
```bash
code day1/prompts/m1-arch-options.md
```
Fill in every `<FILL>` placeholder. The script won't run while any `<FILL>` is left.

**Step 2 — Call Bedrock:**
```bash
python3 day1/scripts/arch_options.py --learner $L
```
**Expected:** `profile=accelya-ai` · Two architecture options printed · Saved to `day1/outputs/`

**Step 3 — Check one hop per option:**
Go through the six questions for at least one hop per option. Mark each answer.

**Step 4 — Score and decide:**
Fill in the HITL scorecard for both options. Write a decision with reasons pointing to specific hops.

**Step 5 — Commit and push:**
```bash
git add day1/outputs day1/prompts && git commit -m "m1 lab1: $L"
git push -u origin day1-$L
```

**If out of time or Bedrock calls:** Use `day1/outputs/m1-arch-options-trainer.md` (the instructor's saved output) to do the hop check instead.

---

## Slide 14 - Lab 1: Checkpoint Before Part 2

**You're ready if:**
- Prompt has role, input, must, must-not, constraints — no `<FILL>` left
- Two options from Bedrock (3 calls or fewer), or trainer's output
- Each hop answer marked `OK`/`VAGUE`/`WRONG` with a reason
- Both options scored on the 5 HITL dimensions, a decision follows
- Branch `day1-<you>` is on GitHub

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `AccessDeniedException` | AI sandbox model access not enabled | Tell the trainer; use the trainer's saved output |
| `ValidationException: model` | Wrong Bedrock model ID | Run the list command the script prints; export `BEDROCK_MODEL_ID` |
| `Unknown operation Converse` | boto3 version too old | `python3 -m pip install -U boto3` |
| `git push → 403` | Not a collaborator yet | Accept the collaborator invite; use a token or `gh auth login` |

---

## Slide 15 - Part 2 Intro: AWS in 60 Minutes, by Deploying

**Part 2 covers:**
- What you'll deploy: 5 AWS services connected in a pipeline
- How to read a SAM template file
- Demo 3: The full build → deploy → upload → read log cycle
- Lab 2: Deploy your own copy of this stack

**The goal:** No AWS console clicking. You read ONE template file, deploy it, upload a file, and read the log — all from the command line.

---

## Slide 16 - Concept 3: What You Will Deploy

**The complete architecture:**

```
You (command line)
    ↓ aws s3 cp <file> s3://$B/raw/
S3 Bucket (raw/ prefix — private)
    ↓ HOP 1: s3:ObjectCreated:* event → Lambda invoked
Lambda Function (ingest · 256 MB · Python 3.12)
    ↓ HOP 2: Lambda calls STS (sync)
STS (AssumeRole → returns temp credentials)
    ↓ HOP 3: Lambda calls S3 as reader-role
S3 validated/ (s3:ListBucket on validated/ only)
    ↓
CloudWatch Logs (JSON lines · 7-day retention)
```

**The five services explained:**

**S3 Bucket (`accelya-m1-<you>`):**
- Private storage, encrypted at rest
- Only files uploaded to the `raw/` folder trigger the Lambda
- Files at the bucket root do NOT trigger it (that's the filter)

**Lambda Function (`accelya-m1-<you>-ingest`):**
- 256 MB memory, 30-second timeout, Python 3.12
- Runs every time a file lands in `raw/`
- Reads the file's metadata (including `correlation-id` if set)
- Counts the rows and logs the result
- Tries to AssumeRole into `reader-role` to list `validated/` files

**CloudWatch Logs (`/aws/lambda/accelya-m1-<you>-ingest`):**
- Every Lambda run writes structured JSON log lines
- 7-day retention — logs deleted after 7 days (set on purpose, never "Never Expire")

**IAM — Two Roles:**
- `ingest-role` — The role the Lambda runs under. It can read the S3 file and call `sts:AssumeRole`.
- `reader-role` — A separate role that can only LIST files in `validated/`. Lambda must "put on" this role before listing.

**CloudFormation Stack (`accelya-m1-<you>`):**
- All 9 resources created together as one unit
- When updated, only changed resources are modified
- When deleted, everything goes away together

---

## Slide 17 - Concept 4: SAM Template Anatomy

**What is SAM?**
SAM = **Serverless Application Model**. It's AWS's simplified way to write CloudFormation templates for serverless apps. SAM templates use shorter syntax — AWS translates them into full CloudFormation before deploying.

**What is CloudFormation?**
AWS's infrastructure-as-code service. You write a YAML file describing what resources you want (Lambda, S3, IAM, etc.) and CloudFormation creates them all together. Think of it as a recipe: you write the recipe once, CloudFormation cooks it.

---

### The `template.yaml` Block-by-Block Explanation

```yaml
Transform: AWS::Serverless-2016-10-31
```
**What it is:** Tells AWS "this is a SAM template, not plain CloudFormation." Without this line, `AWS::Serverless::Function` would be an unknown type and the template would fail.

```yaml
Resources:
  IngestFunction:
    Type: AWS::Serverless::Function
```
**What it is:** Declares an AWS Lambda function resource. SAM's shortcut — expands into a full Lambda plus its IAM execution role and CloudWatch log group automatically.

```yaml
    Properties:
      FunctionName: !Sub 'accelya-m1-${LearnerId}-ingest'
```
**What it does:** Sets the function name. `!Sub` = substitute variables. `${LearnerId}` is replaced by whatever you pass to `--parameter-overrides LearnerId=$L`. So your Lambda is named `accelya-m1-priya-ingest` if your ID is `priya`.

```yaml
      Handler: app.handler
      CodeUri: src/ingest/
```
**What it does:** 
- `Handler` — The Python file and function to call: `app.py` file, `handler` function inside it
- `CodeUri` — Where the code lives on disk: `day1/src/ingest/`

```yaml
      Role: !If [CreateRoles, !GetAtt IngestRole.Arn, !Ref ExistingRoleArn]
```
**What it does:** Chooses which IAM role the Lambda uses:
- If `CreateRoles` condition is true → use the new `IngestRole` IAM role (created by this template)
- If false → use the `ExistingRoleArn` you pass in (fallback when sandbox blocks role creation)

```yaml
      Events:
        RawUpload:
          Type: S3
          Properties:
            Bucket: !Ref RawBucket
            Events: s3:ObjectCreated:*
            Filter:
              S3Key:
                Rules: [{Name: prefix, Value: raw/}]
```
**What it does:** This is the most important block — it creates the connection between S3 and Lambda:
- `Events: RawUpload` — Declares this Lambda is triggered by an S3 event
- `Type: S3` — The trigger source is S3
- `Events: s3:ObjectCreated:*` — Fires when ANY object is created in the bucket
- `Filter: S3Key: Rules: prefix: raw/` — Only triggers for files in the `raw/` folder — not files at the bucket root

**Behind the scenes:** About 8 lines of SAM here automatically creates:
1. An S3 Event Notification (tells S3 to call this Lambda)
2. A Lambda Permission resource (gives S3 permission to invoke this Lambda)
3. The wiring between them

```yaml
Parameters:
```
**What it is:** Input variables for the template. `LearnerId` is a parameter — every learner gets a personalized stack just by passing their ID. One template, many personalized deployments.

```yaml
Globals:
```
**What it is:** Default values applied to every function in the template. If you set `Timeout: 30` in Globals, ALL functions get 30 seconds — but each can override it individually.

---

## Slide 18 - Demo 3: Build → Deploy → Upload → Tail

**The instructor shows live:**

**Step 1 — Load environment variables:**
```bash
source day1/scripts/env.sh trainer
```
Sets `L=trainer`, `B=accelya-m1-trainer-<acct>`, `LG=/aws/lambda/accelya-m1-trainer-ingest`

**Step 2 — Build:**
```bash
cd day1 && sam build
```
**Expected:** `Build Succeeded; .aws-sam/build created`

`sam build` packages your Python code into a deployment artifact inside `.aws-sam/build/` — it copies source files and resolves dependencies.

**Step 3 — Deploy:**
```bash
sam deploy --stack-name accelya-m1-$L $F --parameter-overrides LearnerId=$L
```
**Expected:** `Successfully created stack accelya-m1-<you>`. About 9 resources created. The instructor shows CloudFormation → Resources tab so you can see each resource created.

**What `sam deploy` does:**
1. Uploads the packaged code to an S3 staging bucket
2. Reads `template.yaml`
3. Creates or updates a CloudFormation stack with the name `accelya-m1-<you>`
4. CloudFormation creates all the resources defined in the template:
   - S3 bucket (`accelya-m1-<you>`)
   - Lambda function (`accelya-m1-<you>-ingest`)
   - CloudWatch log group (`/aws/lambda/accelya-m1-<you>-ingest`)
   - IAM roles (`ingest-role`, `reader-role`)
   - Lambda resource permission (allows S3 to invoke)
   - S3 event notification
   - VPC/other optional resources

**Step 4 — Upload a file with a correlation ID:**
```bash
aws s3 cp data/ticket_issue_AI_2026-11-23.csv s3://$B/raw/ \
  --metadata correlation-id=demo-ai-001
```
- `aws s3 cp` — Copies a local file to S3
- `--metadata correlation-id=demo-ai-001` — Attaches a tracking ID to the file (like writing a delivery note on a parcel)
- This is the file from the workspace: `data/ticket_issue_AI_2026-11-23.csv` — airline AI's ticket issue data

**Step 5 — Read the log:**
```bash
aws logs tail $LG --since 5m --format short
```
- `aws logs tail` — Shows the most recent log lines from the Lambda's CloudWatch log group
- `--since 5m` — Only show lines from the last 5 minutes
- `--format short` — Compact display format

**Expected:** A JSON log line showing `25 rows`, `cold` or `warm`, `demo-ai-001` correlation ID.

**Then upload BA's file and tail again:**
```bash
aws s3 cp data/ticket_issue_BA_2026-11-23.csv s3://$B/raw/
```
- This file has no correlation-id metadata — the Lambda should mint (create) one automatically

---

## Slide 19 - Concept 5: Reading a Lambda Log

**Every Lambda invocation writes these log lines in order:**

```
START RequestId: 7c1e…  Version: $LATEST
{"level": "INFO", "service": "accelya-m1-ingest",
  "correlation_id": "demo-ai-001", "message": "file.received",
  "boundary": "s3->lambda", "key": "raw/ticket_issue_AI_….csv",
  "record_count": 25, "cold_start": true, "memory_limit_mb": 256}
{"level": "INFO", "message": "probe.assume_role.ok", …}
END RequestId: 7c1e…
REPORT Duration: 412.55 ms  Billed Duration: 911 ms
Memory Size: 256 MB   Max Memory Used: 88 MB
Init Duration: 498.21 ms
```

**Breaking down each line:**

**`START RequestId: 7c1e…`:**
- A unique ID for THIS specific Lambda run. Lambda assigns it automatically. Think of it as a ticket number for this specific execution — you can trace this entire run by this ID.

**`{"message": "file.received", ...}`:**
- This is YOUR code's log line — the `file.received` event written by the Lambda handler
- `correlation_id` — The tracking ID you set when uploading (`demo-ai-001`) or one minted automatically
- `boundary` — which hop this log came from: `s3->lambda`
- `record_count: 25` — The AI file had 25 rows
- `cold_start: true` — This was the first invocation (Lambda container had to be created)
- `key` — Which file was processed: `raw/ticket_issue_AI_….csv`

**`END RequestId`:**
- Marks the end of this Lambda run

**`REPORT` line:**
- `Duration: 412.55 ms` — How long the Lambda's code ran for (the `handler` function execution time)
- `Billed Duration: 911 ms` — What you're actually charged for: Duration + Init Duration, rounded up
- `Memory Size: 256 MB` — The Lambda's configured memory
- `Max Memory Used: 88 MB` — The most memory actually used during this run
- `Init Duration: 498.21 ms` — Cold start time: time to create the container and load Python libraries. This appears ONLY on cold starts.

**Cold vs Warm calls:**
- **Cold call:** First invocation after Lambda hasn't run for a while. Includes `Init Duration`. Slower.
- **Warm call:** Lambda container is still running. No `Init Duration`. Much faster.

**What is NOT in the logs:**
- No PNRs (passenger data)
- No fare amounts
- No file row contents
- Only counts, keys, and identifiers

---

## Slide 20 - Lab 2: Deploy Your Own Stack

**Your mission:**

1. Ask your AI assistant: "Add `airline_code` (parsed from the object key) to `file.received`" — modify `day1/src/ingest/app.py`
2. Run `python3 day1/tests/test_ingest.py` until all 4 PASS
3. Switch from the AI sandbox to the standard AWS sandbox: `aws configure --profile accelya`, then `source day1/scripts/env.sh <your-id>`
4. Deploy: `cd day1 && sam build && sam deploy --stack-name accelya-m1-$L $F --parameter-overrides LearnerId=$L`
5. Upload AI file with correlation-id, then BA and EK files without one
6. Tail the log: find `Init Duration`, `record_count`, `airline_code`, your correlation ID
7. Write up findings in `day1/reviews/m1-lab2-<you>.md`

**Stretch:** Upload a file to the bucket root (not `raw/`). What happens and why? (Nothing — the filter requires `raw/` prefix.)

**Time:** 30 min | **You ship:** handler change + passing test + stack deployed + 3 files traced + review file pushed

---

## Slide 21 - Lab 2: Step-by-Step Playbook

**Step 1 — Change handler, test:**
```bash
# Ask AI assistant: "Add airline_code (parsed from the key) to file.received"
python3 day1/tests/test_ingest.py
```
**Expected:** `4 PASS` — the 4th check was failing before your change.

**Step 2 — Switch to standard sandbox:**
```bash
aws configure --profile accelya
source day1/scripts/env.sh <your-id>
```
**Expected:** `profile=accelya` · `B` shows your account ID

**Step 3 — Build and deploy:**
```bash
cd day1 && sam build
sam deploy --stack-name accelya-m1-$L $F --parameter-overrides LearnerId=$L
```
**Expected:** `Successfully created stack accelya-m1-<you>` (~2 min)

**Step 4 — Upload AI file with correlation ID:**
```bash
aws s3 cp data/ticket_issue_AI_2026-11-23.csv s3://$B/raw/ \
  --metadata correlation-id=$L-ai-001
```
This uses `data/ticket_issue_AI_2026-11-23.csv` — a file from the workspace with airline AI's ticket data.

**Step 5 — Upload BA and EK files:**
```bash
for f in BA EK; do aws s3 cp data/ticket_issue_${f}_2026-11-23.csv s3://$B/raw/; done
```
- `for f in BA EK` — Loops twice: once for `BA` (British Airways), once for `EK` (Emirates)
- Same files uploaded to `s3://$B/raw/` — the same bucket that triggered the Lambda in Step 4
- These uploads use NO correlation-id metadata — Lambda should mint one

**Step 6 — Read the log:**
```bash
aws logs tail $LG --since 10m --format short
```
**Expected:** Three `file.received` lines with row counts (25, 18, 12), `airline_code` values, and correlation IDs.

**Step 7 — Commit and push:**
```bash
cd .. && git add day1/src day1/reviews
git commit -m "m1 lab2: $L" && git push
```

---

## Slide 22 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- `test_ingest.py` shows `4 PASS`, and `file.received` log lines show `airline_code`
- Three `file.received` lines visible (25, 18, 12 rows). Duplicates may happen — match by key.
- You can report cold starts by request ID from YOUR log
- Your push contains the handler change (not just the review file)
- Your `$L-ai-001` correlation ID appears in the log

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `Requires capabilities: [CAPABILITY_NAMED_IAM]` | New terminal — env vars lost | Run `source day1/scripts/env.sh <you>` again |
| `IndexError in airline_code` | Parser assumes key always has a shape | Make it safe for any key format |
| `AccessDenied: iam:CreateRole` | Sandbox blocks role creation | Use `ExistingRoleArn=<role from trainer>` |
| `… already exists` | Leftover stack or wrong LearnerId | Bucket names are global; check your ID |

---

## Slide 23 - Part 3 Intro: IAM, by Breaking It

**Part 3 covers:**
- Trust policy vs identity policy — the two sides of IAM permissions
- Who calls whom across all course days
- Demo 4: AssumeRole succeed → lock it → fail → fix → succeed again
- Lab 3: your own evidence of this cycle

**The core question:** Every hop between two AWS services asks two questions:
1. Does the CALLER have permission to make this call? (identity policy)
2. Does the TARGET agree to receive this call? (trust policy)

---

## Slide 24 - Concept 6: Identity Policy vs Trust Policy

**The scenario:** Your Lambda function (running as `ingest-role`) wants to "become" `reader-role` temporarily so it can list the `validated/` files. To do this, it calls `sts:AssumeRole`.

**Two policies control this:**

**Identity Policy (on the CALLER — `ingest-role`):**
```json
{"Effect": "Allow",
 "Action": "sts:AssumeRole",
 "Resource": "…:role/accelya-m1-<you>-reader-role"}
```
- Attached TO the caller (Lambda's `ingest-role`)
- Says: "The Lambda is ALLOWED to request assuming `reader-role`"
- Think of it as: "The employee has a key card that says they CAN try to open the manager's office door"

**Trust Policy (on the TARGET — `reader-role`):**
```json
{"Effect": "Allow",
 "Principal": {"AWS": "…:role/…-ingest-role"},
 "Action": "sts:AssumeRole",
 "Condition": {"StringEquals":
   {"sts:ExternalId": "accelya-m1-partner"}}}
```
- Attached TO the target (`reader-role`)
- Says: "`reader-role` TRUSTS `ingest-role` — it can assume me"
- The `Condition` adds a rule: "only if the caller provides the secret password `accelya-m1-partner` (the ExternalId)"
- Think of it as: "The manager's office says 'Employee X can enter, but only if they say the password'"

**What is `sts:AssumeRole`?**
STS = **Security Token Service**. `AssumeRole` is an operation where one AWS identity asks: "Let me temporarily become this other role for 1 hour." STS returns temporary credentials (a new key, secret, and session token) that expire after the session.

**What is `ExternalId`?**
A shared secret between the caller and the target role — like a password. Even if the trust policy allows someone to assume the role, they must also know the correct `ExternalId` to get in. It prevents "confused deputy" attacks — where an attacker tricks an authorized caller into making calls on their behalf.

**Same-account vs Cross-account:**
- **Same account:** If both roles are in the same AWS account, the trust policy alone is sufficient (the identity policy on the caller is a good practice but not strictly required)
- **Cross-account:** Both sides must explicitly allow it — the caller's identity policy AND the target's trust policy must both say yes

---

## Slide 25 - Concept 7: Service-to-Service Auth for the Course

**A preview of every IAM pattern you'll see in this course:**

| Day | Hop | Caller | Needs | Target side |
|-----|-----|--------|-------|-------------|
| D1 | S3 → Lambda | S3 service | — | Lambda resource policy |
| D1 | Lambda → S3 | exec role | `s3:GetObject` on `raw/*` | bucket policy (optional) |
| D1 | Lambda → STS | exec role | `sts:AssumeRole` on reader ARN | role trust policy |
| D5 | ECS task → code | TASK role | whatever code does | — |
| D5 | ECS agent → AWS | EXECUTION role | ECR pull + logs write | — |
| D6 | Lambda → SQS | exec role | `sqs:SendMessage` on queue ARN | queue policy (optional) |
| D6 | SQS → Lambda | exec role (poller) | `sqs:ReceiveMessage` + `sqs:DeleteMessage` | — |
| D8 | Lambda → SageMaker | exec role | `sagemaker:InvokeEndpoint` | endpoint ARN |

**The pattern to remember:** Every hop has a caller identity (what it's allowed to do) and a target side (what it trusts). Both must be right for the call to succeed.

**Two different ECS roles explained:**
- `TASK role` — What YOUR code inside the container is allowed to do
- `EXECUTION role` — What the ECS agent (the manager starting the container) is allowed to do (pull images, write logs)

---

## Slide 26 - Demo 4: AssumeRole ok → Denied → Fixed

**The instructor shows live:**

**Step 1 — Baseline: upload and see it work:**
```bash
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run1/
sleep 15; aws logs tail $LG --since 2m --format short
```
**Expected:** `assume_role.ok` · `list.ok` (can list `validated/`) · `list.denied` (cannot list `raw/` — reader-role has no permission on `raw/`)

**Step 2 — Lock the trust policy:**
```bash
sam deploy --stack-name accelya-m1-$L $F \
  --parameter-overrides LearnerId=$L TrustMode=locked
```
- `TrustMode=locked` — Adds the `ExternalId` requirement to the trust policy — now the caller MUST provide the secret
- Wait ~10 seconds for IAM changes to propagate

**Step 3 — Try again, see it fail:**
```bash
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run2/
sleep 15; aws logs tail $LG --since 1m --format short
```
**Expected:** `ERROR probe.assume_role.denied · AccessDenied` — the Lambda called AssumeRole but the trust policy rejected it (no ExternalId provided)

**Step 4 — Read the trust policy:**
```bash
aws iam get-role --role-name accelya-m1-$L-reader-role \
  --query Role.AssumeRolePolicyDocument
```
**Expected:** The `sts:ExternalId` condition is visible in the trust policy — proof that the lock is active

**Step 5 — Fix it (provide the ExternalId):**
```bash
sam deploy --stack-name accelya-m1-$L $F \
  --parameter-overrides LearnerId=$L TrustMode=locked \
    ProbeExternalId=accelya-m1-partner
```
- `ProbeExternalId=accelya-m1-partner` — Passes the correct secret to the Lambda so it can include it when calling AssumeRole

**Step 6 — Try again, see it work:**
```bash
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run3/
sleep 15; aws logs tail $LG --since 1m --format short
```
**Expected:** `probe.assume_role.ok` is back — the Lambda now sends the ExternalId and the trust policy allows it

**Step 7 — Intentionally break a deploy:**
```bash
sam deploy --stack-name accelya-m1-$L-dup $F --parameter-overrides LearnerId=$L
```
Deploying a second stack with the same `LearnerId` — bucket names must be globally unique, so this will FAIL.

```bash
aws cloudformation describe-stack-events --stack-name accelya-m1-$L-dup
```
**Expected:** Events shown newest first. The ROOT CAUSE is the earliest failure event that isn't "creation cancelled."

---

## Slide 27 - Lab 3: Make AssumeRole Succeed, Fail, Succeed

**Your mission:**

1. Upload to `raw/run1/` — capture `probe.assume_role.ok`, `list.ok` (validated/), `list.denied` (raw/)
2. Redeploy with `TrustMode=locked`, upload to `raw/run2/`, capture the `AccessDenied` line
3. In one line: which policy denied it? (Answer: the `reader-role` trust policy's `ExternalId` condition) Show proof with `aws iam get-role`
4. Redeploy with `ProbeExternalId=accelya-m1-partner`, upload to `raw/run3/`, capture the ok
5. Answer the six boundary questions for hop 2 (Lambda → STS)
6. Stretch: Remove `IngestCanAssumeReader` and test — does it still work? (Same-account, so yes — trust policy alone suffices.)

**Time:** 35 min | **You ship:** `day1/reviews/m1-lab3-<you>.md` pushed

---

## Slide 28 - Lab 3: Step-by-Step Playbook

**Step 1 — Load env and baseline upload:**
```bash
source day1/scripts/env.sh <your-id> && cd day1
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run1/
sleep 15; aws logs tail $LG --since 2m --format short
```
**Expected:** `assume_role.ok` · `list.ok` · `list.denied`

**Step 2 — Lock the trust:**
```bash
sam deploy --stack-name accelya-m1-$L $F \
  --parameter-overrides LearnerId=$L TrustMode=locked
```
**Expected:** `UPDATE_COMPLETE` — only `ReaderRole` changed

**Step 3 — Upload and capture denial:**
```bash
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run2/
sleep 15; aws logs tail $LG --since 1m --format short
```
**Expected:** `ERROR probe.assume_role.denied · AccessDenied`

**Step 4 — Fix with ExternalId:**
```bash
sam deploy --stack-name accelya-m1-$L $F --parameter-overrides \
  LearnerId=$L TrustMode=locked ProbeExternalId=accelya-m1-partner
```
**Expected:** `UPDATE_COMPLETE`. Wait ~10s for IAM propagation.

**Step 5 — Upload again:**
```bash
aws s3 cp data/ticket_issue_EK_2026-11-23.csv s3://$B/raw/run3/
sleep 15; aws logs tail $LG --since 1m --format short
```
**Expected:** `probe.assume_role.ok` restored

**Step 6 — Write it up:**
```bash
cd .. && git add day1/reviews
git commit -m "m1 lab3: $L" && git push
```

---

## Slide 29 - Lab 3: Checkpoint Before Wrap-Up

**You're ready if:**
- Three log lines captured: `ok` → `AccessDenied` → `ok` again
- You can name which policy denied it (trust policy's `ExternalId` condition) and show the proof from `aws iam get-role`
- The hop-2 six-question table is complete
- Review file is pushed to `day1-<you>`

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| Still `ok` after locking | `UPDATE_COMPLETE` not confirmed, or `ProbeExternalId` was also passed | Wait 10s for IAM, then upload again |
| No probe lines at all | Lambda ran in fallback mode (roles couldn't be created) | Check `day1/demo/probe_trace_example.log` for what the lines should look like |
| Dup stack events confusing | Events shown newest first | Scroll to the earliest failure that isn't "creation cancelled" |
| Dup stack stuck in `ROLLBACK_COMPLETE` | CloudFormation rollback finished but stack still exists | Cleanup script deletes it |

---

## Slide 30 - Part 4 Intro: Review, Push, Clean Up

**Part 4 covers:**
- Five anti-patterns spotted today
- Push your branch
- Run cleanup script
- Interim feedback + attendance

---

## Slide 31 - Review: Anti-Patterns

**Anti-pattern 01 — Prompt with no context:**

| What it looks like | Why it goes wrong |
|-------------------|-------------------|
| Opening the AI chat with no AGENTS.md, no glossary, and asking for code | The AI has no rules to follow — it guesses. Output uses generic names, unsafe IAM, no logging structure |

**Do this instead:** Attach `AGENTS.md`, the glossary, and the six-question table before asking. Ask for TWO options.

---

**Anti-pattern 02 — Trusting a confident AI table:**

| What it looks like | Why it goes wrong |
|-------------------|-------------------|
| AI fills in the six-question table perfectly formatted — so it must be right | The AI can produce a perfectly formatted table with WRONG content. Formatting confidence ≠ correctness. |

**Do this instead:** Check at least one hop per option yourself. Mark VAGUE or WRONG.

---

**Anti-pattern 03 — Logging the payload:**

| What it looks like | Why it goes wrong |
|-------------------|-------------------|
| `print(event)` or logging file row contents "to help debugging" | Log files are visible to many readers and retained longer than necessary. Logging passenger data or file contents is a security risk. |

**Do this instead:** Log keys, counts, and `correlation_id` only. Day 2 formalizes this as the logging contract.

---

**Anti-pattern 04 — Wildcard IAM to make it work:**

| What it looks like | Why it goes wrong |
|-------------------|-------------------|
| `s3:*` on `*` because `AccessDenied` was annoying | This grants ALL S3 actions on ALL resources — including deleting other buckets. Very dangerous. |

**Do this instead:** Find WHICH policy denied the call (identity, trust, or boundary), then fix only that specific policy with the minimum needed permission.

---

**Anti-pattern 05 — Reading the wrong error in CloudFormation:**

| What it looks like | Why it goes wrong |
|-------------------|-------------------|
| Debugging `ROLLBACK_IN_PROGRESS` or `creation cancelled` events | These are cleanup messages that happen AFTER the real failure. Reading them tells you nothing. |

**Do this instead:** Scroll to the bottom of `describe-stack-events` — the earliest non-cancelled failure is the root cause.

---

## Slide 32 - Review: Before You Leave the Room

**Final checklist:**

```bash
git status          # check nothing unpushed
git push            # push your branch
bash day1/scripts/cleanup_day1.sh $L
```

**What `cleanup_day1.sh` does:**
- Empties the S3 bucket (deletes all uploaded files)
- Deletes both CloudFormation stacks (main stack + any `dup` stack you created)
- Deletes IAM roles created by the stack
- The left-overs check at the end should print nothing — confirming everything is gone

**Why cleanup matters:**
- The Pluralsight sandbox caps you at 10 Lambda functions for the whole course
- Leaving stacks running consumes resources and counts against your limit
- Clean up every single day

**Homework:** Re-read `docs/service-boundary-6q.md` before tomorrow.

---

## Slide 33 - Day 1 → Day 2

**What comes tomorrow — Day 2: Agentic AI Foundations & The Logging Contract**

| What | What it means |
|------|---------------|
| **WE BUILD** | Prompt and context patterns — role, constraints, examples, non-goals, output format. Extend AGENTS.md together. |
| **WE FIX** | The logging contract — one JSON shape, a `correlation_id` on every line, no payloads, agreed levels, as a file the AI must follow |
| **WE REVIEW** | HITL on a peer's output — critique a weak function, regenerate it with the contract, score a neighbour's work |

**Day 1 → Day 2 connection:**
- Today's "AI improves with context" → Tomorrow's structured prompt patterns
- Today's "no PNRs in logs" → Tomorrow's formal logging contract v1.0
- Today's manual review → Tomorrow's standardized HITL review process

**Keep your sandbox keys handy. Your branch `day1-<you>` is where Day 2 starts.**

---

## Slide 34 - Day 1: Wrapped

**Summary of what you accomplished today:**

**You Saw:**
- The same AI prompt produce completely different quality output based on context alone
- A Lambda cold start read straight from the CloudWatch REPORT line

**You Deployed:**
- A working S3 → Lambda → CloudWatch pipeline using SAM
- A file upload triggered a Lambda that processed it and wrote structured logs

**You Broke:**
- `sts:AssumeRole` — you saw it work, then intentionally locked it with `TrustMode=locked` and watched it fail with `AccessDenied`, then fixed it by providing the correct `ExternalId`

**Core principle of Day 1:**
_"Context in. Evidence out."_
- The quality of AI output depends entirely on the context you provide
- Don't trust what the AI says worked — read the logs and prove it
- Understand WHY permissions fail before fixing them

**Next:** Day 2 — Agentic AI Foundations & The Logging Contract · Tue 09:30

---

## Key Terms Glossary

| Term | Simple Explanation |
|------|-------------------|
| **AWS** | Amazon Web Services — Amazon's cloud computing platform (servers, storage, AI services) |
| **S3** | Simple Storage Service — AWS file storage in the cloud (like Google Drive for data) |
| **Lambda** | AWS serverless function — runs your code when triggered, no server needed |
| **CloudWatch** | AWS monitoring service — collects logs, metrics, and alarms from all services |
| **CloudWatch Logs** | Where Lambda writes its execution logs — searchable via `aws logs tail` |
| **CloudFormation** | AWS infrastructure-as-code — creates all resources from a YAML template |
| **SAM** | Serverless Application Model — simpler way to write CloudFormation for serverless apps |
| **IAM** | Identity and Access Management — AWS's permission system (who can do what) |
| **IAM Role** | A set of permissions that a service "wears" — like an employee badge |
| **Identity Policy** | Attached TO the caller — what the caller is ALLOWED to do |
| **Trust Policy** | Attached TO the target — who the target TRUSTS to call it |
| **AssumeRole** | STS operation where one identity temporarily becomes another role |
| **ExternalId** | A shared secret password for AssumeRole — prevents confused deputy attacks |
| **STS** | Security Token Service — AWS service for temporary credentials |
| **S3 Event Notification** | Tells S3 to invoke Lambda when files are uploaded |
| **Lambda Resource Policy** | Permission on Lambda itself — which services can invoke it |
| **Cold Start** | First Lambda invocation after idle — slower because container is created |
| **Warm Call** | Subsequent Lambda invocations — faster because container already running |
| **correlation_id** | A tracking ID linking all log entries for one event across services |
| **AGENTS.md** | Context file that tells the AI assistant the project rules and vocabulary |
| **HITL** | Human-In-The-Loop — a human reviews AI output before it's accepted |
| **Bedrock** | AWS service for calling AI models (Claude, Llama) via API |
| **boto3** | Python AWS SDK — the library Python uses to talk to AWS |
| **AWS Profile** | A named set of AWS login credentials stored on your computer |
| **ARN** | Amazon Resource Name — unique identifier for any AWS resource (like a full address) |
| **S3 Prefix** | A "folder" path inside a bucket — `raw/` means only files in the raw folder |
| **Stack** | A CloudFormation collection — all resources created together as one unit |
| **Change Set** | CloudFormation's preview of what will change before deploying |
| **Event Source** | What triggers a Lambda — S3 upload, SQS message, API call, etc. |
| **Push vs Pull** | Push: sender calls receiver. Pull: receiver checks for messages. |
| **Sync vs Async** | Sync: caller waits for response. Async: caller doesn't wait. |
| **Visibility Timeout** | How long SQS hides a message while a consumer processes it |
| **Init Duration** | Cold start time — creating the Lambda container and loading libraries |
| **Billed Duration** | What AWS charges for: Duration + Init Duration, rounded up to 1ms |
| **sandboxes** | Practice AWS environments provided by Pluralsight — isolated from real AWS |
| **learner ID** | Your unique ID (like `priya`, `jr18`) — used to personalize resource names |
| **Git branch** | A personal copy of the codebase to work on without affecting others |
| **`git clone`** | Downloads the entire codebase to your computer |
| **`git commit`** | Saves a snapshot of your code changes locally |
| **`git push`** | Uploads your saved code to the shared GitHub repository |
| **`git checkout -b`** | Creates a new personal branch and switches to it |
| **`pip install`** | Downloads and installs Python packages listed in requirements.txt |
| **Venv** | Python virtual environment — isolated Python workspace per project |
| **`aws configure`** | Sets up AWS credentials (access key, secret, region) on your terminal |
| **`aws sts get-caller-identity`** | Asks AWS "who am I?" — verifies your credentials are working |
| **`aws s3 cp`** | Copies a file between your computer and an S3 bucket |
| **`aws logs tail`** | Shows recent CloudWatch log entries for a Lambda function |
| **`aws iam get-role`** | Shows an IAM role's policies, including its trust policy |
| **`aws cloudformation describe-stack-events`** | Shows the history of a CloudFormation deployment |
| **CSV** | Comma-Separated Values — a simple text file format for tabular data |
| **JSON** | JavaScript Object Notation — structured data format used for log lines |
| **YAML** | Human-readable file format for configuration — used in SAM templates |
| **PNR** | Passenger Name Record — airline booking reference number |
| **ticket_number** | Unique ID for a flight ticket — primary key in the ticket state machine |
| **fare_class** | Seat category (Economy Saver, Business, Flex) — determines refund rules |
| **airline_code** | Two-letter airline identifier (AI = Air India, BA = British Airways, EK = Emirates) |
| **payload** | The actual data content of a message or event |
| **idempotent** | Same operation repeated produces same result — safe to retry |
| **dead-letter queue (DLQ)** | Where failed messages go after max retries for investigation |
| **observability** | The ability to understand what a system is doing from its outputs |
| **scope** | Which specific actions and resources a permission covers |
| **confused deputy** | An attack where a legitimate service is tricked into acting on an attacker's behalf |
| **least privilege** | Security principle: give only the minimum permissions needed, nothing more |
| **readiness check** | Automated verification that your environment is correctly set up |
| **no-op** | An operation that does nothing — the desired state already exists |
