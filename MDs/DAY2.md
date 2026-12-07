# DAY 2 - Module 2: Agentic Development Using AWS
### Topic: Prompts, Failure Modes & The Logging Contract
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Tue 24 Nov, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 2 is about:**

Day 2 builds on what you deployed on Day 1. Today there are **no AWS deployments** — the focus is on three skills that determine the quality of everything you build going forward:

1. **Write structured prompts** — Learn to write prompts with 5 specific sections so the AI produces reviewable, production-quality code — not generic code you have to throw away.
2. **Catch AI mistakes** — Learn the 6 predictable ways AI-generated code fails, so you can spot them before they cause bugs in production.
3. **Issue the logging contract** — Agree on ONE standard shape for every log line in this course, with a script that checks it automatically. Every module from Day 2 onwards is reviewed against this contract.

**Key details:**
- **No deploys today** — All work is in Python files, prompts, and review documents
- **4 demos · 3 labs** — 4 instructor demonstrations, 3 hands-on exercises

---

## Slide 2 - Day 1 → Day 2 Transition

**How today connects to yesterday:**

| Yesterday | Today |
|-----------|-------|
| Context improved AI output — same prompt, AGENTS.md attached gave a much better Lambda | Learn HOW to write that context on purpose, using 5 sections |
| Lambda logged keys and counts, never file rows | That becomes a formal CONTRACT FILE with an automated checker |
| You marked hop answers OK, VAGUE, or WRONG | Today: 6 named failure modes + a harness that scores code |

**Setup task:** Pull the latest `main` branch — it has `day2/` folder and `docs/LOGGING_CONTRACT.md`:
```bash
git pull
```

**Important note:** All data files in the repo are **synthetic** (fake, made-up data). Never replace them with real data.

---

## Slide 3 - By 13:30 You Will Be Able To

**Six things you'll accomplish today:**

| # | Task | Plain-English meaning |
|---|------|-----------------------|
| 01 | Write a 5-section prompt | Role, context, examples, non-goals, output format — and measure the difference with a test harness |
| 02 | Engineer the context | Choose which files the AI reads so you stop pasting the same rules into every prompt |
| 03 | Compare 3 architectures | Get 3 variants from Bedrock and score them on a 5-dimension scorecard |
| 04 | Name AI failure modes | Find: hallucinated APIs, missing error paths, over-abstraction, payload logging, wrong rules, silent failures |
| 05 | Apply the logging contract | One JSON shape, `correlation_id` on every line, no payloads, checked by a script |
| 06 | Review a peer's code | Score your neighbour's Lambda handler with the HITL checklist, including logging conformance |

---

## Slide 4 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity | What's covered |
|------|----------|----------------|
| 09:30 | Sync and set up | Pull main, create day2 branch, activate venv, set up AI sandbox for Lab 1 |
| 09:45 | Part 1: Prompt & Context Engineering | Demo 1 (one-liner vs 5 sections), Demo 2 (3 architectures), Lab 1 |
| 10:40 | Part 2: AI Failure Modes | Six failure modes, Demo 3 (critique weak handler), Lab 2 |
| 11:40 | Break | 15 minutes |
| 11:55 | Part 3: The Logging Contract | Contract explained, Demo 4 (agentic fix loop), Lab 3 |
| 13:10 | Part 4: Review and Wrap | Anti-patterns, push branch, Day 3 preview |

---

## Slide 5 - Lab 0: Sync Setup

**Goal:** Get today's environment ready before any work starts.

---

### Step 1 — Set up AI sandbox (for Lab 1 only)

```bash
aws configure --profile accelya-ai
aws configure set aws_session_token <TOKEN> --profile accelya-ai
```

Same as Day 1 — this is the Pluralsight AI sandbox with a 3-hour limit, used only for Lab 1 (Bedrock calls).

**Expected:** Token line only if the sandbox provides one. Nothing is deployed today.

---

### Step 2 — Activate virtual environment and set your ID

```bash
python3 -m venv .venv          # first time only
source .venv/bin/activate && pip install -q -r requirements.txt
source day1/scripts/env.sh priya
```

**What is a virtual environment (venv)?**
A venv is an isolated Python workspace. It keeps this project's packages separate from other Python projects on your computer — like a separate toolbox per project.

- `python3 -m venv .venv` — Creates a new isolated Python environment in a folder called `.venv`
- `source .venv/bin/activate` — "Enters" the environment (on Windows: `.venv\Scripts\activate`)
- `pip install -r requirements.txt` — Installs all required Python packages inside the venv
- `-q` = quiet mode (less output)

**Expected:** `L=priya` printed.

---

### Step 3 — Push Day 1 work, then switch to main

```bash
git add day1 && git commit -m "m1: $L" && git push
git checkout main && git pull
```

- Saves and uploads any unsaved Day 1 work first
- Then switches to `main` branch and pulls the latest (which includes `day2/` folder)

**Expected:** Your Day 1 branch is safe on GitHub; `main` now has `day2/` folder.

---

### Step 4 — Create today's branch

```bash
git checkout -b day2-$L
```

**Expected:** `Switched to a new branch 'day2-<you>'`

---

### Step 5 — See the contract checker work

```bash
python3 day2/scripts/check_logs.py day2/data/day1_sample.log
```

**What is `check_logs.py`?**
A Python script that reads log lines and checks if they follow the logging contract (correct keys, correct format). Think of it as a grammar checker, but for log files.

**What is `day2/data/day1_sample.log`?**
A synthetic (fake) log file from yesterday's Lambda runs — used here as example input to test the checker.

**Expected:** `7 non-conformant records` — 7 log lines in the Day 1 sample don't meet the new standard.

---

### Step 6 — See the test harness fail on purpose

```bash
python3 day2/tests/run_and_check.py
```

**What is `run_and_check.py`?**
A test harness — a script that runs your Lambda handler against test cases and checks whether the output passes all rules. Think of it as an automated exam for your code.

**Expected:** `"The handler is still the stub."` — The handler file exists but is empty. You build it in Lab 3.

---

## Slide 6 - Part 1 Intro: Prompt & Context Engineering

**Part 1 covers:**
- The 5-section anatomy of a technical prompt
- Demo 1: one-liner vs 5-section prompt, scored by the harness
- Context engineering — how to put rules in files so every prompt inherits them
- Demo 2 and Lab 1: generate 3 architecture options and score them

---

## Slide 7 - Concept 1: Anatomy of a Technical Prompt

**Core idea:** The AI fills every gap you leave with its own assumptions. Each section of a good prompt closes one kind of gap.

**The 5 sections — template at `day2/prompts/m2-handler-prompt.md`:**

| Section | What it contains | What gap it closes |
|---------|-----------------|-------------------|
| **ROLE** | "Senior Python engineer, Accelya settlement platform, code reviewed before merge" | Tells the AI what level of code to produce — adds error handling, tests, and care |
| **CONTEXT** | Point to: `AGENTS.md`, `LOGGING_CONTRACT.md`, `refund_rules.json`, one synthetic fixture record | What rules and data to follow — avoids repeating rules in every prompt |
| **EXAMPLES** | Input → expected output: "fare_class K, scheduled, 4120.00 → APPROVE · R-SAVER · 3090.00" | Pins edge cases — settles rounding rules and rule ordering |
| **NON-GOALS** | "No factories. No AWS calls. Never log body, names, emails, amounts." | Stops over-building and accidental security issues |
| **OUTPUT FORMAT** | "One Python file for handler.py, then 5 lines: decisions and why" | Makes output easy to review and diff (compare changes) |

**What is a "fixture record"?**
A sample data record (fake/synthetic) used as a standard test input. Like using the same practice patient file when training a medical system.

**What is `refund_rules.json`?**
A file containing the business rules for refund decisions in JSON format — the "rulebook" the Lambda must follow. Example: "fare class K + cancellation before departure = 75% refund."

**What is `fare_class`?**
Airline seat category (like Economy Saver, Flexi, Business). Different fare classes have different refund policies.

**The five principles:**
1. **Role sets the bar** — "Reviewed before merge" tells the AI this code is production-quality, not a demo
2. **Context beats repetition** — Point at files; don't paste rules into every prompt
3. **Examples pin edge cases** — One worked example locks in the rounding logic and rule order
4. **Non-goals stop over-building** — Explicitly saying what NOT to do prevents surprises
5. **Output format makes it checkable** — One file, then its decisions = easy to compare and review

---

## Slide 8 - Demo 1: One-Liner vs 5-Section Prompt

**What the instructor shows:**

**Step 1 — One-liner prompt, no context:**
```
"Write a Lambda that processes cancellation events and decides refunds."
```
Save the AI's answer as `/tmp/v1.py`.

**Expected:** Generic code with broad names, possibly unsafe patterns.

**Step 2 — Score with the harness:**
```bash
python3 day2/tests/run_and_check.py /tmp/v1.py
```
**Expected:** Several FAIL lines — the code doesn't meet the contract or business rules.

**Step 3 — Open the 5-section template:**
```bash
code day2/prompts/m2-handler-prompt.md
```
Fill in `<FILL>` markers live with the room.

**Step 4 — New chat, same model, 5-section prompt:**
Attach these files: `AGENTS.md`, `docs/LOGGING_CONTRACT.md`, `refund_rules.json`.
Save the answer as `/tmp/v2.py`.

**Expected:** Functions not factories, `Decimal` money type, JSON log lines.

**Step 5 — Score v2:**
```bash
python3 day2/tests/run_and_check.py /tmp/v2.py
```
**Expected:** Better score. The room compares the actual numbers — a tie or regression is a finding worth discussing.

**The lesson:** 6/6 from the harness is evidence for 6 test cases — not proof the code is perfect. Human review still matters. Judge prompts by their scores, not by how professional they look.

---

## Slide 9 - Concept 2: Context Engineering

**Core idea:** A prompt is for THIS task. Context is for EVERY task. Write it once in files, version it in git, review it like code.

**What the AI reads before writing any code:**

| File | What it contains |
|------|-----------------|
| `AGENTS.md` | Coding rules: naming conventions, IAM rules, logging rules, money handling, no speculative abstraction |
| `glossary/airline.md` | The airline vocabulary: `pnr`, `fare_class`, `od_pair`, `settlement` |
| `LOGGING_CONTRACT.md` | The one JSON log shape, required keys, allowed-key list |
| `refund_rules.json` | The business rules as structured data, not prose |
| `day2/data/` (fixture) | One synthetic data record pasted directly into the prompt |

**How different tools read this context:**
- **Devin:** Reads the entire open repository automatically — AGENTS.md is always visible
- **GitHub Copilot:** Reads `.github/copilot-instructions.md` plus any files you attach with `#file:`

**The five principles:**
1. **Write it once** — A rule in AGENTS.md applies to every prompt, for everyone, forever
2. **Data over prose** — Rules as JSON + a fixture record leave nothing open to interpretation
3. **Smallest useful set** — Attach only what this task needs. Five targeted files beat fifty irrelevant ones.
4. **Review context changes** — A bad line in AGENTS.md is a bug in every future AI answer
5. **Today's addition** — `LOGGING_CONTRACT.md` now joins the mandatory context (every prompt must include it from today)

**What is "speculative abstraction"?**
Writing complex, reusable code structures when you only have one use case. Like building a giant multi-restaurant ordering system when you only have one restaurant. AGENTS.md says: no speculative abstraction — plain functions only.

---

## Slide 10 - Demo 2: Three Architecture Variants

**What the instructor shows:**

**Step 1 — Open the architecture prompt:**
```bash
code day2/prompts/m2-arch-variants.md
```
5-section prompt with 3 `<FILL>` markers — volume, ordering, one extra non-goal. Fill with the room.

**Step 2 — One Bedrock call, three options:**
```bash
python3 day1/scripts/arch_options.py --learner trainer --profile accelya-ai \
  --options 3 --prompt day2/prompts/m2-arch-variants.md --out-dir day2/outputs
```
- `--options 3` — Ask for 3 architecture options instead of 2
- `--profile accelya-ai` — Use the AI sandbox credentials
- `--prompt` — Use today's prompt file instead of yesterday's
- `--out-dir day2/outputs` — Save results in `day2/outputs/`

**Expected:** `profile=accelya-ai` printed, then three options. Only 1 Bedrock call used.

**Step 3 — Copy the scorecard:**
```bash
cp day2/reviews/m2-arch-scorecard.template.csv \
  day2/reviews/m2-arch-scorecard-trainer.csv
```
Creates a personal copy of the scoring template (CSV = spreadsheet file).

**Step 4 — Score one dimension together:**
Example: Does `correlation_id` survive EVERY hop in each option? Mark each option 0–3.

**Expected:** Scores differ between options; the evidence column explains why.

**Step 5 — Decide and commit:**
```bash
git add day2/outputs day2/reviews && git commit -m "m2: arch variants"
```
Prompt, AI answer, and scorecard are all versioned together — they tell the full story.

---

## Slide 11 - Lab 1: Your Mission

**Your mission:**

1. Fill all 3 `<FILL>` markers in `day2/prompts/m2-arch-variants.md` in your own words
2. One Bedrock call with `--options 3 --profile accelya-ai`
3. Copy the scorecard template and score all 3 options on all 5 dimensions with one line of evidence each
4. Write a Decision line under the totals: which option and why
5. Commit and push your day2 branch

**Stretch:** Ask Bedrock which option breaks first at 10x the peak load. Does its answer match your scalability scores?

**Who:** Pairs — one person drives, one person scores

---

## Slide 12 - Lab 1: Step-by-Step Playbook

**Step 1 — Fill the prompt:**
```bash
code day2/prompts/m2-arch-variants.md
```
No `<FILL>` left before running — the script refuses to run if any remain.

**Step 2 — Ask for three options:**
```bash
python3 day1/scripts/arch_options.py --learner $L --profile accelya-ai \
  --options 3 --prompt day2/prompts/m2-arch-variants.md --out-dir day2/outputs
```
**Expected:** Saved to `day2/outputs/m2-arch-variants-<you>.md`

**Step 3 — Copy the scorecard:**
```bash
cp day2/reviews/m2-arch-scorecard.template.csv \
  day2/reviews/m2-arch-scorecard-$L.csv
```
Open in Excel, Numbers, or your text editor.

**Step 4 — Score 15 cells with evidence:**
```
observability,...,3,1,2,"A: cid in SQS attribute; B: lost at SNS"
```
5 dimensions × 3 options = 15 cells. Each cell needs a one-line reason.

**What is `cid in SQS attribute`?**
`cid` = correlation ID. If Option A passes the correlation ID as an SQS message attribute, it survives the hop. If Option B loses it at SNS, that's a problem.

**Step 5 — Decide:**
```
Decision: option A - highest total, and the only one with a DLQ per hop
```

**What is a DLQ (Dead Letter Queue)?**
A DLQ is a holding area for messages that failed processing — like a "failed delivery" bin at a post office. Having one per hop means no message is silently lost.

**Step 6 — Commit and push:**
```bash
git add day2/outputs day2/reviews day2/prompts && git commit -m "m2 lab1: $L"
git push -u origin day2-$L
```

---

## Slide 13 - Lab 1: Checkpoint Before Part 2

**You're ready if:**
- Prompt has all 5 sections, no `<FILL>` left
- Three options: your Bedrock call OR `day2/samples/m2-arch-variants-sample.md`
- All 15 scorecard cells filled with evidence
- A decision that follows from the scores
- Branch `day2-<you>` is on GitHub

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `No usable profile / ExpiredToken` | AI sandbox keys missing or expired | Re-run `aws configure --profile accelya-ai` |
| Fewer than 3 options | Bedrock call failed or partial | Note it as a finding; score `day2/samples/m2-arch-variants-sample.md` instead |
| Budget guard: 3 calls | Already used your allowance | Reuse output. Use `--force` only if first call errored. |
| `git push rejected` | Branch not created from latest main | Run `git push -u origin day2-$L` |

---

## Slide 14 - Part 2 Intro: AI Failure Modes

**Part 2 covers:**
- The 6 ways AI-generated code predictably fails (with airline examples)
- Demo 3: critique a deliberately weak handler, then run it and watch it crash
- Lab 2: find, classify, and document the defects yourself

**Key idea:** AI code doesn't fail randomly — it fails in the same 6 patterns every time. Once you know them, you can spot them in seconds.

---

## Slide 15 - Concept 3: Six AI Failure Modes

**Learn these once and you'll spot them in every AI-generated function:**

---

**Failure Mode 01 — Hallucinated API**
> *Looks right, doesn't exist*

**Example:**
```python
json.loads(body, strict_mode=True)
```
The parameter `strict_mode` doesn't exist in Python's `json.loads()`. The AI invented it. The code looks plausible but crashes immediately when it runs.

**Real-world analogy:** Asking for directions and being told "take the third exit at the roundabout" — but there are only two exits. Confident and wrong.

---

**Failure Mode 02 — Missing Error Path**
> *Happy path only*

**Example:**
One cancellation record is missing `fare_class`. The code crashes with `KeyError` because the AI only wrote the case where everything is present. The entire SQS batch gets retried as a result.

**What is "happy path"?** The code path that runs when everything works perfectly. Missing error paths = code that works in demos but fails with real data.

---

**Failure Mode 03 — Over-Abstraction**
> *Patterns with nothing to abstract*

**Example:**
An abstract strategy class + a factory + one concrete implementation — to handle a 3-line business rule. The AI adds layers of complexity because it has seen many design patterns, not because they're needed here.

**Real-world analogy:** Hiring a full project management department to organize your personal calendar.

---

**Failure Mode 04 — Payload Logging**
> *Debugging by dumping*

**Example:**
```python
logger.info(f"Processing {event}")
```
This writes the entire event to CloudWatch — which may contain passenger names, email addresses, fare amounts. That's a data leak.

---

**Failure Mode 05 — Wrong Business Rule**
> *Confident and incorrect*

**Example:**
- No-show cancellations ignored (wrong — they have different refund rules)
- Uses `float` arithmetic: `925.575` rounds to `925.57` instead of the correct `925.58`

**What is a float?** A number stored with floating-point binary representation. It has rounding errors — `0.1 + 0.2` in Python gives `0.30000000000000004`, not `0.3`. For money, this is never acceptable.

**What is `Decimal`?** Python's `Decimal` type does exact arithmetic. `Decimal('0.1') + Decimal('0.2')` = exactly `0.3`. Always use `Decimal` with `ROUND_HALF_UP` for money.

---

**Failure Mode 06 — Silent Failure**
> *The error disappears*

**Example:**
```python
except Exception:
    pass
```
The exception is caught and thrown away. The refund message never gets sent — but nothing is logged either. The error is invisible.

**Real-world analogy:** A smoke alarm that detects smoke but turns off instead of ringing.

---

## Slide 16 - Demo 3: Critique the Weak Handler

**What the instructor shows:**

**Step 1 — Open the weak handler:**
```bash
code day2/demo/weak_cancellation.py
```
50 lines of Python with **10 deliberately planted defects**.

**Step 2 — Ask the AI to review it:**
```
"Review this file against AGENTS.md. List every defect with line,
category (6 failure modes) and fix. Do not rewrite it."
```
**Note:** The instruction "Do not rewrite it" is important — you want a list of defects, not a silently fixed version.

**Expected:** A defect list — usually 6–8 of the 10 planted defects found.

**Step 3 — Compare AI list vs human list:**
Whiteboard: which defects did you catch? Which did the AI catch? Which were missed by both?

**Step 4 — Run the weak handler:**
```bash
python3 day2/demo/weak_cancellation.py
```
(AWS client is a stub — no real AWS calls)

**Expected:** It logs the entire event (payload logging defect), then crashes:
```
TypeError: JSONDecoder.__init__() got an unexpected keyword argument 'strict_mode'
```

**Step 5 — Classify the crash:**
This is Failure Mode 01: **Hallucinated API** — `strict_mode` doesn't exist. Proven by running it.

**The lesson:** The AI is a good reviewer AND a confident author of bugs. Use it to review — but never skip running the code.

---

## Slide 17 - Lab 2: Your Mission

**Your mission:**

1. Read `day2/demo/weak_cancellation.py` yourself first. Target: find 8 of the 10 defects.
2. Then ask your AI assistant for its review. Add what it found that you missed, marking which came from you vs the AI.
3. Classify every defect: failure mode (or "other"), line number, one-line fix.
4. Score the weak handler on the HITL template (5 dimensions × 0–3).
5. Run it. Record only the exception type and line number — do NOT paste the output (it dumps synthetic PII).

**Stretch:** Ask the AI to fix only the error-path defects, then run the harness on its fixed version.

**Who:** Everyone. Pairs compare lists at the 25-minute mark.

---

## Slide 18 - Lab 2: Step-by-Step Playbook

**Step 1 — Read it yourself first (10 min):**
```bash
code day2/demo/weak_cancellation.py
```
Build your own list before getting AI help.

**Step 2 — Ask the AI:**
```
"Review against AGENTS.md. Each defect: line, failure mode, fix."
```

**Step 3 — Merge into one table:**
```
| line | defect            | failure mode      | found by | fix                  |
| 46   | strict_mode param | hallucinated API  | both     | json.loads(body)     |
```
Every defect classified, with its source (you / AI / both).

**Step 4 — Score with HITL template:**
```bash
cp docs/HITL_REVIEW_TEMPLATE.md day2/reviews/m2-weak-critique-$L.md
```
**Expected:** Low total score and a REVISE verdict.

**Step 5 — Run it, record the first failure:**
```bash
python3 day2/demo/weak_cancellation.py
```
**Expected:** Record type + line only. Example: `TypeError, line 45`. Do NOT paste the full output — it contains synthetic passenger data.

**Step 6 — Commit and push:**
```bash
git add day2/reviews && git commit -m "m2 lab2: $L" && git push
```

---

## Slide 19 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- At least 8 defects found, each with a line number
- Every defect classified into a failure mode
- Each defect tagged with who found it (you / AI / both)
- HITL score with evidence per dimension
- First failure recorded as type + line, with NO pasted output

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `ModuleNotFoundError: boto3` | Virtual environment not activated | `source .venv/bin/activate`, then rerun |
| It didn't crash | Running the wrong file | Make sure you ran `day2/demo/weak_cancellation.py` on the fixtures, not your own file |
| The AI rewrote the file | Prompt asked to "fix" not "review" | Revert: `git checkout -- day2/demo`, then ask for review only |
| Unsure of the category | Edge case | Use 'other' with a reason — the discussion is the point |

---

## Slide 20 - Part 3 Intro: The Logging Contract

**Part 3 covers:**
- The contract explained line by line
- Why payloads must never appear in logs
- Demo 4: the agentic fix loop — feed failures back to the AI, loop until passing
- Lab 3: build the handler to 6/6 passes, then peer review

**The contract is now a course standard** — every module from Day 2 onwards is checked against it.

---

## Slide 21 - Concept 4: The Logging Contract

**What is a "logging contract"?**
An agreed-upon standard for what every log line must look like. Think of it as the format rules for filling out an official form — every field has a defined name, type, and rule. No extra fields allowed unless approved.

**The rule:** One JSON object per application log record. Every key has a value rule, so passenger data can't sneak in.

---

**A conformant (correct) log line:**
```json
{"ts": "2026-11-24T05:12:09Z",
 "level": "INFO",
 "service": "accelya-m2-cancellation",
 "correlation_id": "c-91a002",
 "boundary": "sqs->lambda",
 "message": "cancellation.decided",
 "event_id": "evt-1002",
 "fare_class": "K",
 "refund_rule_id": "R-SAVER",
 "decision": "APPROVE"}
```

---

**The 6 required keys — EVERY log line must have all 6:**

| Key | What it is | Example |
|-----|-----------|---------|
| `ts` | Timestamp in ISO format | `"2026-11-24T05:12:09Z"` |
| `level` | Log severity | `"INFO"`, `"WARNING"`, `"ERROR"` |
| `service` | Which Lambda/service wrote this | `"accelya-m2-cancellation"` |
| `correlation_id` | The tracking ID for this event | `"c-91a002"` |
| `boundary` | Which hop this log is from | `"sqs->lambda"` |
| `message` | The event name (not prose) | `"cancellation.decided"` |

**Additional rules:**
- **Allow-listed keys only** — Unknown keys fail the checker. `message` ≤ 64 characters. `decision` must be one of a fixed list (enum). `pnr` must be exactly 6 characters.
- **Message = event name** — `"cancellation.decided"` is correct. `"Processing cancellation for Ms Rao"` is WRONG (prose + PII).
- **Log levels have meaning:**
  - `INFO` = an outcome (something happened)
  - `WARNING` = a recoverable issue (something unusual but handled)
  - `ERROR` = a failure + non-empty `error_type` key (required)
- **A checker enforces it** — `check_logs.py` skips Lambda's own `START`/`REPORT` lines (which don't follow JSON format). Tests in `test_checker.py` prove the checker works correctly.

**What is an "enum"?**
A fixed list of allowed values. Like a form field that only accepts "YES" or "NO" — any other value is rejected.

**What MUST NEVER appear in logs:**
```python
# NEVER:
# body            (raw request data)
# passenger_name  (PII)
# contact_email   (PII)
# fare_amount     (financial data)
```

---

## Slide 22 - Concept 5: Why No Payloads

**Three separate reasons — any one alone is sufficient:**

---

**Reason 1 — PII (Privacy / Data Leak)**

Logs are read by more people, retained longer, and have fewer access controls than your database:
- Engineers debugging at 2am
- Log aggregation tools
- Monitoring dashboards

A passenger name or email in a log line = a data leak. The regulation consequences can be severe.

---

**Reason 2 — Cost**

AWS CloudWatch charges for log ingestion (~$0.50 per GB is a common example).

If every event logs the full payload:
- 1 event = maybe 500 bytes
- 1 million events/day = 500 MB/day
- 365 days × 500 MB = ~175 GB/year of logs
- That's ~$87/year just for logs — before you add application logs, CloudTrail, etc.

Logging identifiers and counts instead: maybe 10x smaller.

---

**Reason 3 — Log Line Size Limits**

CloudWatch has a hard limit: **1 MB per log event**.

If a payload is large (say, a full CSV row), the log line might exceed 1 MB and get cut off or rejected — exactly when you're trying to debug a critical issue.

**Summary:** Identifiers and counts tell you WHAT happened. When you need the DETAILS, go to the data store (DynamoDB, S3) under its own access controls.

---

## Slide 23 - Demo 4: The Agentic Fix Loop

**What the instructor shows:**

**Step 1 — Check the Day 1 sample log:**
```bash
python3 day2/scripts/check_logs.py day2/data/day1_sample.log
```
**Expected:** 7 violations:
- Extra keys not on the allow-list
- Raw exception text in a log line
- A free-text record (not structured JSON)

**Step 2 — Decide each violation:**
```python
# init_age_s   → drop it (not on the allow-list)
# error        → rename to error_type (required by contract)
# prefix       → raise a PR to add it to the contract?
```
**Rule:** The contract changes by pull request (PR) only — not by editing it to match whatever the AI wrote.

**What is a "pull request (PR)"?**
A formal way to propose a change to a shared file — the change is reviewed before being accepted. Like submitting a form to request a policy change.

**Step 3 — Score the 5-section handler from Demo 1:**
```bash
python3 day2/tests/run_and_check.py /tmp/v2.py
```
**Expected:** Some FAIL lines — specific rule names are shown for each failure.

**Step 4 — Feed FAIL lines back to the assistant:**
```
"The harness reports: <paste FAIL lines>. Fix only these,
following docs/LOGGING_CONTRACT.md."
```
**Key:** "Fix only these" — prevents a full rewrite. You want a targeted fix.

**Step 5 — Rerun until 6/6:**
```bash
python3 day2/tests/run_and_check.py /tmp/v2.py
```
Repeat Steps 4–5 until all checks pass. Count how many loops it takes.

**The lesson:** A machine-checkable standard turns "code review" into an automated feedback loop. You set the standard. The AI iterates until it meets it.

---

## Slide 24 - Lab 3: Build the Handler to 6/6

**Your mission:**

1. Fill `day2/prompts/m2-handler-prompt.md` (all 5 sections). Attach the context files it lists.
2. Generate `handler.py`. For a failed record: return its `messageId` in `batchItemFailures` + write one `ERROR` log.
3. Run the harness. Paste FAIL lines back to the AI until 6/6 PASS. Count the loops.
4. Push. Review a neighbour's handler: check harness, rules, failure paths, design.

**Stretch:** Add a second contract-conformant `WARNING` when a refund exceeds 50,000 INR — without logging the amount.

**What is `batchItemFailures`?**
When a Lambda processes an SQS batch and one record fails, it shouldn't fail the whole batch. Instead, return only the failing record's ID in `batchItemFailures` — SQS will retry just that record.

**Who:** Everyone. Swap with your neighbour at the 30-minute mark.

---

## Slide 25 - Lab 3: Step-by-Step Playbook

**Step 1 — Fill the 5-section prompt:**
```bash
code day2/prompts/m2-handler-prompt.md
```
No `<FILL>` left; paste one fixture record into the CONTEXT section.

**Step 2 — Generate the handler:**
Ask the AI assistant. Save the answer as:
`day2/src/cancellation/handler.py`

**Expected:** Plain functions (not classes), `Decimal` money, structured JSON log lines.

**Step 3 — Run the harness:**
```bash
python3 day2/tests/run_and_check.py
```
Note your score. Add `-v` to see every bad log line in detail.

**Step 4 — Feed FAIL lines back:**
```
"Fix only these harness failures: <paste>"
```
Loop until 6/6. Write the loop count in your prompt file.

**Step 5 — Commit and push:**
```bash
git add day2/src day2/prompts
git commit -m "m2 lab3: $L 6/6" && git push
```
**Expected:** GitHub shows your handler at 6/6.

**Step 6 — Review your neighbour's handler:**
```bash
P=priya; git fetch
git show origin/day2-$P:day2/src/cancellation/handler.py > /tmp/peer.py
python3 day2/tests/run_and_check.py /tmp/peer.py
```
- `git show origin/day2-$P:...` — Fetches your neighbour's file from their branch on GitHub without checking out their branch
- `> /tmp/peer.py` — Saves it to a temporary file for review
- Note: sockets are blocked — no real AWS calls

**Expected:** Write review in `HITL_REVIEW-m2-priya.md`, add, commit, push.

---

## Slide 26 - Lab 3: Checkpoint Before Wrap-Up

**You're ready if:**
- Handler passes 6/6 on the harness
- Filled prompt and loop count are committed
- Peer review covers rules and failure paths — not only the harness score
- If your peer's logs aren't conformant, `Observability` score is ≤ 1
- Everything pushed to `day2-<you>`

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `not a single JSON object` | Used Python `logging` with an f-string | Use `json.dumps({...})` to emit one dict per line |
| `refund_amount = '925.57'` | Used `float` arithmetic | Use `Decimal` and `ROUND_HALF_UP` always |
| `handler crashes (KeyError)` | Record `m-08` has no `fare_class` | Catch it; log `ERROR` with `error_type`; return `{"batchItemFailures": [{"itemIdentifier": "m-08"}]}` |
| `correlation_id not traceable` | Record `m-10` has no correlation ID | Mint one; reuse it on every log line for that record |

---

## Slide 27 - Part 4 Intro: Review, Push, Wrap

**Part 4 covers:**
- Five anti-patterns seen today
- Push your branch
- Day 3 preview

---

## Slide 28 - Review: Anti-Patterns

**Five things the review checklist will catch from tomorrow onwards:**

---

**Anti-pattern 01 — One-line prompts**

| What happened | What to do instead |
|---------------|--------------------|
| "Write a Lambda that processes cancellation events" — one sentence, nothing else | Five sections. Context in files. One worked example with input → expected output |

---

**Anti-pattern 02 — Trusting the first answer**

| What happened | What to do instead |
|---------------|--------------------|
| Code looks clean and idiomatic — must be right | Run it. The harness and the checker are the judge, not whether it looks good |

---

**Anti-pattern 03 — Asking AI to "fix everything"**

| What happened | What to do instead |
|---------------|--------------------|
| Pasting all failures at once and getting a full rewrite back | Feed specific FAIL lines. Fix only those. Count the loops. |

**Why this matters:** If you paste everything and get a full rewrite, you can't tell which fix addressed which problem. You lose traceability.

---

**Anti-pattern 04 — Float money**

| What happened | What to do instead |
|---------------|--------------------|
| `round(amount * 0.75, 2)` — float arithmetic for refund calculation | `Decimal + ROUND_HALF_UP`, always. `925.575` MUST become `925.58`, not `925.57` |

---

**Anti-pattern 05 — Logging to debug**

| What happened | What to do instead |
|---------------|--------------------|
| Dumping the full event "just for now, while developing" — becomes permanent | Log identifiers and counts only. Use the data store for the actual details. |

---

## Slide 29 - Review: Before You Leave the Room

**Final checklist:**
- Lab 1: arch variants + scorecard pushed
- Lab 2: weak-handler critique pushed
- Lab 3: handler at 6/6 + your peer review pushed
- End the AI sandbox (nothing was deployed today — no cleanup script needed)
- **Tonight:** Reread `docs/LOGGING_CONTRACT.md`. It's on every review from Day 2 onwards.

```bash
git status      # check nothing unpushed
git push        # push your branch

python3 day2/tests/run_and_check.py
# Should show: 6/6 checks pass. Ready for peer review.
```

**Note:** No AWS resources were created today, so no `cleanup_day1.sh` needed. Just end the sandbox.

---

## Slide 30 - Day 2 → Day 3

**Tomorrow: Batch Pipeline Design on AWS**

Today's prompt, context, and contract habits get applied to a real pipeline design — before writing any processor code.

| What | What it means |
|------|---------------|
| **WE DESIGN** | The S3 zone model — Raw → Validated → Curated: what each zone is and why it exists |
| **WE DECIDE** | Validation rules: airline code, fare class, OD pair, PNR format — which records are valid vs quarantined |
| **WE DRAFT** | A BRD (Business Requirements Document) drafted by Bedrock AI — human reviewed, with the logging contract as a mandatory requirement |

**What is an "OD pair"?**
Origin-Destination pair — the departure airport and arrival airport for a flight. Example: `BOM-LHR` = Mumbai to London Heathrow.

**What is a "BRD"?**
Business Requirements Document — a document describing what a system must do from a business perspective (not technical), before any code is written.

**Keep your day2 branch. Day 3 starts from main again.**

---

## Slide 31 - Day 2: Wrapped

**Summary of what you accomplished today:**

**You Prompted:**
- Compared prompts by their harness scores, not by how polished they looked
- Learned the 5 sections that make a prompt produce reviewable code

**You Caught:**
- Hallucinated APIs, missing error paths, and payload logs — both by reading and by running
- Learned that the AI both reviews well AND confidently authors bugs

**You Issued:**
- A logging contract with an automated checker — every module from now on is reviewed against it
- Added `LOGGING_CONTRACT.md` to the mandatory context in every future prompt

**Core principle of Day 2:**
_"Spec in. Standard out."_
- Write a proper spec (5-section prompt) → get reviewable code
- Apply the logging standard → catch violations automatically, not by opinion

**Next:** Day 3 — Batch Pipeline Design on AWS · Wed 09:30

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Virtual environment (venv)** | Isolated Python workspace per project — each project has its own packages |
| **pip** | Python package installer — downloads and installs libraries |
| **requirements.txt** | List of Python packages needed for a project |
| **5-section prompt** | Structured AI prompt: Role, Context, Examples, Non-Goals, Output Format |
| **Harness** | Automated test runner that scores code against predefined rules |
| **run_and_check.py** | The test harness for today — runs handler against test cases and checks output |
| **check_logs.py** | Script that reads log lines and verifies they follow the logging contract |
| **Conformant** | A log line that correctly follows all logging contract rules |
| **Hallucinated API** | A function/parameter the AI invented that doesn't actually exist |
| **Happy path** | The code path that runs when all inputs are valid and nothing goes wrong |
| **KeyError** | Python crash when you try to access a dictionary key that doesn't exist |
| **Over-abstraction** | Writing complex code structures (factories, strategy patterns) for a simple problem |
| **Payload logging** | Writing full event data (names, amounts) to logs — a data/security issue |
| **Silent failure** | An exception that is caught but ignored — the error disappears without being logged |
| **float** | Python number type with rounding errors — never use for money |
| **Decimal** | Python exact-precision number type — always use for money calculations |
| **ROUND_HALF_UP** | Rounding rule: 925.575 → 925.58 (rounds 5 up) — standard financial rounding |
| **batchItemFailures** | Lambda return format listing only the failed records in an SQS batch for retry |
| **SQS** | Simple Queue Service — AWS message queue where events wait to be processed |
| **correlation_id** | Unique ID assigned to one event, repeated on every log line related to it |
| **boundary** | Which hop a log line comes from (e.g., `sqs->lambda`) |
| **allow-listed keys** | Only approved key names are permitted in a log line — all others fail |
| **enum** | A fixed set of allowed values — `decision` can only be `APPROVE`, `REJECT`, or `REVIEW` |
| **PII** | Personally Identifiable Information — passenger names, emails, phone numbers |
| **pull request (PR)** | A formal proposal to change a shared file, reviewed before merging |
| **diff** | A comparison showing exactly what changed between two versions of a file |
| **DLQ (Dead Letter Queue)** | Storage for messages that failed processing — prevents silent message loss |
| **HITL scorecard** | 5-dimension review form (Correctness, Security, Observability, Scalability, Cost) each scored 0–3 |
| **fixture record** | A sample data record (always synthetic) used as standard test input |
| **refund_rules.json** | Business rules for refund decisions stored as a structured JSON file |
| **fare_class** | Airline seat category (Economy Saver, Flexi, Business) — determines refund policy |
| **BRD** | Business Requirements Document — describes what a system must do, before any code |
| **OD pair** | Origin-Destination pair — departure and arrival airports for a flight (e.g., BOM-LHR) |
| **message = event name** | Log messages must be short event names like `cancellation.decided` — not prose sentences |
| **git show origin/...** | Fetches a specific file from another branch on GitHub without changing your branch |
| **Loop count** | How many rounds of AI feedback it took to reach 6/6 — a measure of prompt quality |
| **mint** | Create a new unique ID when one isn't provided by the caller |
| **speculative abstraction** | Writing complex reusable structures when you only have one use case — forbidden by AGENTS.md |
