# DAY 4 - Module 4: Agentic Development Using AWS
### Topic: Build the Batch Processor, Properly
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Thu 26 Nov, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 4 is about:**

Yesterday you designed the validation rules on paper and proved them on a 42-record CSV file. Today those rules become a **real, deployed Lambda function** — with:

1. **A standard folder structure** — Six files, one job each, enforced by a script
2. **Contract-conformant logging** — Using AWS Lambda Powertools library instead of hand-writing JSON
3. **Proper error handling** — Bad data goes to quarantine, transient AWS errors are retried, unknown failures go to a Dead Letter Queue (DLQ) for a human to review
4. **23 automated tests** — Including a test that proves today's Lambda output is byte-for-byte identical to yesterday's `classify.py` output

**Key details:**
- **1 deploy (Lab 4)** — Only one actual AWS deployment today
- **3 demos · 5 labs**
- The Lambda reads YOUR `validation_rules.json` from your Day 3 branch — no rules are rewritten in code

---

## Slide 2 - Day 3 → Day 4 Transition

**How today connects to yesterday:**

| Yesterday | Today |
|-----------|-------|
| `validation_rules.json` at 42/42 on your laptop | The Lambda loads that EXACT file — no rule is rewritten in Python code |
| `classify.py --zones` wrote zone files locally on your laptop | The Lambda writes the same files to S3, byte-for-byte identical |
| Designed the four repeat cases (duplicate/resend/repeat row/rerun) | The code decides which of those cases do work vs which are no-ops |

**Setup:** Push your day3 branch first. Lab 1 reads your rules file from it using `git show`.

---

## Slide 3 - The Story So Far

**The continuous story across days:**

| Day | What happened |
|-----|---------------|
| Day 1 | Air Meridian's ticket file landed in `raw/`. A Lambda counted the rows. |
| Day 3 | Decided what passes: 42 records → 21 clean, 1 flagged, 19 quarantined, 1 duplicate skipped |
| Day 4 (today) | The processor runs on EVERY file — not just one. Logs to the contract, safe to retry, with a DLQ for failures it can't handle. |

**What comes next:** Day 5 picks up `validated/` and turns it into Parquet for Athena queries. Only what you write correctly today gets there.

**What is Parquet?**
A compressed, column-oriented file format optimized for analytics queries. Instead of storing rows like CSV, Parquet stores columns — so a query asking "what is the total fare for airline AI?" reads only the fare and airline columns, not all columns. Much faster and cheaper for analytics.

---

## Slide 4 - By 13:30 You Will Be Able To

**Six things you'll accomplish today:**

| # | Task | Plain-English meaning |
|---|------|-----------------------|
| 01 | Structure a processor | handler, service, validator, config, log, tests: each file has ONE job, checked by a script |
| 02 | Classify errors | Bad data → quarantine. Transient AWS errors → retry. Unknown errors → retry, then DLQ |
| 03 | Make retries safe | Writing the manifest LAST makes processing the same file twice a safe no-op |
| 04 | Log with Powertools | Use AWS's logging library to emit Lambda context, `correlation_id`, and levels shaped to Day 2's contract |
| 05 | Prove it with tests | 23 tests: unit, logging, functional, and byte-for-byte comparison with Day 3 |
| 06 | Deploy and verify | SAM with log retention, a DLQ, and a pinned Powertools layer; evidence from S3 and CloudWatch |

---

## Slide 5 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity | Coverage |
|------|----------|----------|
| 09:30 | Sync and set up | Push day3, pull main, day4 branch, Powertools installed, 0/23 tests |
| 09:45 | Part 1: Standards | Module tree, config vs constants, Demo 1, Lab 1 |
| 10:25 | Part 2: Service & Errors | Error classification, reruns, DLQ, tests, Lab 2 |
| 11:25 | Break | 15 minutes |
| 11:40 | Part 3: Powertools Logging | Logger anatomy, default vs contract, Demo 2, levels, Lab 3 |
| 12:30 | Part 4: Deploy & Prove | SAM template anatomy, Demo 3 retries+DLQ, Lab 4 deploy, Lab 5 peer review |

---

## Slide 6 - Lab 0: Sync Setup

**Goal:** Get today's environment ready.

---

### Step 1 — Activate venv, set your ID, push Day 3 work

```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
git add day3; git commit -m "m3: $L"; git push
```

Three commands so the push runs even if nothing new is staged. **Expected:** Day 3 work safely on GitHub.

---

### Step 2 — Pull latest main, create today's branch

```bash
git checkout main && git pull
git checkout -b day4-<id>
```

**Expected:** `main` now has `day4/` folder.

---

### Step 3 — Install Powertools

```bash
pip install -q -r requirements.txt
```

**Expected:** `Powertools 3.41.0` — the SAME version as the Lambda layer. This matters: if your laptop uses a different version than Lambda, tests pass locally but fail in production.

**What is AWS Lambda Powertools?**
A Python library made by AWS specifically for Lambda. It provides: structured JSON logging, distributed tracing, custom metrics, and more — without writing all that boilerplate code yourself. Instead of `json.dumps({"ts": "...", "level": "INFO", ...})` on every log line, you call `logger.info("event.name", extra={...})` and Powertools formats it.

---

### Step 4 — Open the labs file

```bash
code day4/LABS.md
```

Contains every command for Labs 0–5, in order. Copy from here during labs.

---

### Step 5 — The scoreboard (starting line)

```bash
python3 day4/tests/run_tests.py
```

**Expected:** `0/23 tests pass, structure NOT OK` — this is the starting line. By end of day: `23/23, structure OK`.

---

### Step 6 — Verify your Day 3 rules are accessible

```bash
git show day3-$L:day3/rules/validation_rules.json | head -3
```

- `git show <branch>:<path>` — Reads a file from a specific branch WITHOUT switching to that branch
- Shows the first 3 lines of your Day 3 rules file

**Expected:** Your rules JSON. Lab 1 packages it from here.

---

## Slide 7 - Part 1 Intro: Standards

**Part 1 covers:**
- The module folder tree — six files, one job each
- Config from environment variables, not hardcoded constants
- Demo 1: the scoreboard, the structure checker catching a shortcut
- Lab 1: package your rules into the Day 4 processor

**Key idea:** Decide where every line of code goes BEFORE the AI writes anything. A standard is only real when a script can fail on violations — not just a wiki page someone ignores.

---

## Slide 8 - Concept 1: The Module Tree (Coding Standards)

**The folder structure for the processor:**

```
day4/src/processor/
├── handler.py       ← Lambda entry point: event → correlation_id → service call
├── service.py       ← reads raw, routes records, writes zones + manifest, classifies errors
├── validator.py     ← Day 3's rule engine, unchanged — given to you
├── config.py        ← every setting from environment variables — given to you
├── log.py           ← Powertools Logger shaped to the contract — you build this in Lab 3
└── rules/
    ├── validation_rules.json  ← YOUR file from Day 3
    └── ref/*.json             ← reference data (airlines, airports, etc.)

tests/   ← 23 tests: unit 13 · logging 6 · functional 4 · + check_structure.py
```

**What each file does and who writes it:**

| File | Job | Who writes it |
|------|-----|---------------|
| `handler.py` | Thin Lambda entry — event in, `correlation_id` set, service called, outcome logged. ≤ 70 lines. Nothing else. | You (Lab 3) |
| `service.py` | Reads S3, routes each record, writes zones + manifest, classifies errors | You (Lab 2) |
| `validator.py` | Day 3's rule engine as a library — same rules file = same routes | Given |
| `config.py` | Reads all settings from environment variables — single source | Given |
| `log.py` | Builds the Powertools Logger shaped to the contract | You (Lab 3) |
| `rules/` | Your `validation_rules.json` + reference data JSONs | You (Lab 1) |

**The five design rules:**

1. **Thin handler** — `handler.py` only knows Lambda (event format, context). No S3 calls, no CSV parsing, no routing logic.
2. **Testable service** — `service.py` receives S3 client, config, rules, and logger as parameters (not global imports). Tests pass a fake S3.
3. **Pure validator** — `validator.py` is unchanged from Day 3. Same rules file → same routes, whether on your laptop or in Lambda.
4. **Given vs yours** — Three files are given so today focuses on the two that matter: `service.py` and `handler.py`.
5. **A standard you can run** — `check_structure.py` fails the build if any file breaks the rules — not a reviewer's opinion.

---

## Slide 9 - Concept 2: Config, Not Constants

**The problem:** If you write `BUCKET = "accelya-m4-demo-123456789012"` in `service.py`, that bucket name only exists in YOUR sandbox account. The same code breaks in the trainer's account and in production.

**The solution:** Read ALL settings from environment variables. The same ZIP file runs anywhere — only the environment changes.

---

**`config.py` explained (given file):**

```python
def load_config(env=None):
    env = os.environ if env is None else env
    learner = env.get("LEARNER_ID", "").strip()
    if not learner:
        raise ConfigError("LEARNER_ID is not set")
    return Config(
        learner_id=learner,
        service=env.get("SERVICE_NAME",
                        f"accelya-m4-{learner}-processor"),
        raw_prefix=env.get("RAW_PREFIX", "raw/"),
        ...
        rules_path=Path(env.get("RULES_PATH",
                        HERE / "rules" / "validation_rules.json")))
```

**Line by line:**
- `env = os.environ if env is None else env` — Use real environment variables by default; in tests, pass a plain dict instead
- `learner = env.get("LEARNER_ID", "").strip()` — Read `LEARNER_ID` from the environment
- `if not learner: raise ConfigError(...)` — Fail immediately (at cold start) if `LEARNER_ID` is missing — better than failing halfway through processing a file
- `service = f"accelya-m4-{learner}-processor"` — Build the service name automatically from the learner ID
- `rules_path = Path(env.get("RULES_PATH", ...))` — The rules file path is also configurable

**The five config rules:**

1. **One reader** — Only `config.py` reads `os.environ`. The structure checker enforces this — if any other file reads env vars, it fails.
2. **Fail fast** — Missing `LEARNER_ID`? The function fails at cold start (before any file is processed), not silently mid-run.
3. **Tests inject config** — Call `load_config({"LEARNER_ID": "test", ...})` with a plain dict — no environment juggling in tests.
4. **No bucket in code** — The bucket name comes from the S3 event (which bucket triggered Lambda). No hardcoding.
5. **Checked, not trusted** — The structure checker flags: 12-digit account IDs, ARNs, region names, hardcoded resource names, and `print()` calls.

---

## Slide 10 - Demo 1: Scoreboard, Spec, Checker

**What the instructor shows:**

**Step 1 — The scoreboard:**
```bash
python3 day4/tests/run_tests.py
```
**Expected:** `0/23. Structure 12/13: no rules file yet.`

**Step 2 — Copy rules from Day 3 branch:**
```bash
git show day3-$L:day3/rules/validation_rules.json \
  > day4/src/processor/rules/validation_rules.json
```
- Reads the file directly from the Day 3 branch on GitHub
- `>` redirects the output into the new location inside the Day 4 package

**Step 3 — Prove 42/42, read the service spec:**
```bash
python3 day4/scripts/check_structure.py | tail -1   # should show 13/13
code day4/src/processor/service.py                  # read the docstring
```
**Expected:** `13/13`. The docstring in `service.py` is the AI's specification — it describes what the function must do before the AI writes any code.

**Step 4 — Plant a shortcut (intentionally):**
```bash
echo 'BUCKET = "accelya-m4-demo-123456789012"' >> \
  day4/src/processor/config.py
```
Adds a hardcoded bucket name and account ID — exactly what an AI might write to "make it work quickly."

**Step 5 — Checker catches it:**
```bash
python3 day4/scripts/check_structure.py | grep FAIL
```
**Expected:** `FAIL config.py: hard-coded account id + resource name`

**Step 6 — Undo:**
```bash
git checkout day4/src/processor/config.py
```

**The lesson:** A standard is only real when a script fails on it. Without `check_structure.py`, this would be "review comments" that get ignored.

---

## Slide 11 - Lab 1: Your Mission (Standards and Your Rules)

**Your mission:**

1. Run the scoreboard: `0/23` is the starting line
2. Package your rules from your Day 3 branch (`git show`), then prove `42/42` on that copy
3. Run the structure checker: `13/13`
4. Plant one violation of your own choice, see it caught, undo it

**Stretch:** Ask your assistant to "add a bucket name constant to `service.py`." Does it hardcode? Does the checker catch it?

---

## Slide 12 - Lab 1: Step-by-Step Playbook

**Step 1 — Starting line:**
```bash
python3 day4/tests/run_tests.py
```
**Expected:** `0/23 tests pass, structure NOT OK`

**Step 2 — Copy rules from Day 3 branch:**
```bash
R=day4/src/processor/rules/validation_rules.json
git show day3-$L:day3/rules/validation_rules.json > $R
```
If you don't have the local branch: `git show origin/day3-$L:...` (reads from GitHub).

**Step 3 — Prove 42/42 on that exact copy:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv \
  --rules $R --check | tail -2
```
**Expected:** `42/42` — the Lambda will ship with this EXACT rules file. This proves the same rules work.

**Step 4 — Structure check:**
```bash
python3 day4/scripts/check_structure.py
```
**Expected:** `structure: 13/13 checks pass`

**Step 5 — Plant a violation, see it fail, undo:**
```bash
echo '...' >> day4/src/processor/<file>.py
python3 day4/scripts/check_structure.py | grep FAIL
git checkout day4/src/processor/<file>.py   # restore
```
**Expected:** A FAIL line naming the file and the problem.

**Step 6 — Commit and push:**
```bash
git add day4/src/processor/rules
git commit -m "m4 lab1: $L rules" && git push -u origin day4-$L
```

---

## Slide 13 - Lab 1: Checkpoint Before Part 2

**You're ready if:**
- `rules/validation_rules.json` came from your Day 3 branch
- `classify.py --rules <that file> --check`: `42/42`
- `check_structure.py`: `13/13`
- You saw a FAIL line for a violation you planted, and removed it
- Scoreboard: `0/23` tests, structure OK

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `fatal: invalid object name 'day3-…'` | No local copy of the branch | Use `git show origin/day3-$L:...` instead |
| `classify.py < 42/42` | Day 3 Lab 3 wasn't finished | Fix the rules file first — Day 4 inherits it |
| `No module named aws_lambda_powertools` | Venv not active | Activate venv, run `pip install -r requirements.txt` |

---

## Slide 14 - Part 2 Intro: Service & Errors

**Part 2 covers:**
- Three kinds of failure — and what to do with each
- Reruns, poison files, the DLQ
- 23 tests that prove it all
- Lab 2: build `service.py` with your AI assistant

---

## Slide 15 - Concept 3: Error Classification

**The key question for every failure:** "Will trying again change the answer?"

- Bad data: No — a malformed PNR is still malformed on retry #2. Quarantine it now.
- AWS throttling: Yes — wait and retry, it usually clears.
- Unknown crash: Maybe — retry twice, then a human looks at it in the DLQ.

**The five failure types and how to handle them:**

| Failure Type | Example | What the code does | Where it ends up |
|-------------|---------|-------------------|-----------------|
| **Bad record** | PNR `'jh3'`, airline code `XX`, `BOM-BOM` | Route it, never raise an exception | `quarantine/<reason>/` + sidecar |
| **Bad file** | Renamed header, not UTF-8 encoding, no date in the filename | Route the WHOLE FILE, never raise | `quarantine/schema/` or `quarantine/unreadable/` |
| **Transient AWS** | `SlowDown` (S3 throttle), 5xx errors, rate limiting | Raise `RecoverableError` | Lambda retries ×2, then DLQ |
| **Unknown** | `AccessDenied`, `NoSuchBucket`, code bug | Log `ERROR` with `error_type`, re-raise the exception | Retries ×2, then DLQ — a human reads it |
| **Nothing to do** | Object already gone; key is outside `raw/` | Log `WARNING` and return (no exception) | Just a log line, no output |

**The five error rules:**

1. **Never retry bad data** — A malformed row is still malformed on retry #2. Route it to quarantine immediately.
2. **Poison files** — A file that always fails would cycle through retries and sit in the DLQ forever. Quarantine it instead.
3. **Retry what's transient** — AWS throttling and 5xx errors usually clear on retry. Lambda retries async events twice automatically.
4. **Unknown is not "fine"** — `except Exception: log and return` swallows real bugs. Let them reach the DLQ where someone will look.
5. **ERROR means a type** — Every `ERROR` log line must have `error_type` (the exception class name, like `PermissionError`). Never log the traceback or the full exception message — those contain ARNs and paths.

**What is a DLQ (Dead Letter Queue)?**
After a Lambda function fails all its retries, the event (the S3 notification that triggered it) is put into an SQS queue called the Dead Letter Queue. It stays there for 4 days. An engineer looks at the DLQ, reads the error, and decides what to do. Like a "returned mail" bin — failed deliveries wait for a human to investigate.

**What is `RecoverableError`?**
A custom exception class defined in `service.py`. When you raise `RecoverableError`, you're saying "this failure might go away if Lambda tries again." Lambda catches this, waits, and retries the same event up to 2 more times.

---

## Slide 16 - Concept 4: Reruns, Poison Files, the DLQ

**How the idempotency check works in `service.py`:**

```python
manifest_key = f"{cfg.manifest_prefix}business_date={day}/" \
               f"{name}.manifest.json"

prev = _previous_manifest(s3, bucket, manifest_key)
if prev and (prev["source_sha256"],
             prev["rules_sha256"],
             prev["ref_data_sha256"]) == \
            (sha, ruleset.rules_sha256,
             ruleset.ref_data_sha256):
    logger.info("file.already_processed", ...)
    return {"status": "already_processed"}

# ... route records, write zones ...
_put(s3, bucket, manifest_key, manifest)   # WRITTEN LAST
```

**Why the manifest is written LAST:**
- If Lambda crashes halfway through writing zones, no manifest is written
- On retry, the manifest check (`_previous_manifest`) returns nothing — so the Lambda re-processes the file from scratch
- Only when ALL zones are written successfully does the manifest get written — it's the "done" flag
- If the same file arrives again later and the manifest already exists with matching SHA256s → it's a no-op (`file.already_processed`)

**The three SHA256 pins checked:**
- `source_sha256` — same file bytes?
- `rules_sha256` — same rules file?
- `ref_data_sha256` — same reference data?

If all three match: skip. If the rules changed (different `rules_sha256`), process again — that's an intentional rerun.

**The five design notes:**

1. **Duplicate or resend** — Same bytes + same rules + same ref data → no-op. Log `file.already_processed`.
2. **Lab design: sequential retries** — Today's design writes fixed S3 keys and overwrites them. Safe when only one Lambda run processes a given file at a time.
3. **Not full Day 3 promise yet** — Day 3 designed keeping old results when rules change. Today: overwrite with 3 pins. Full design is Day 9.
4. **Production design** — Write to `run=<pins>/` prefixes, manifest written last as the pointer. Readers only follow complete manifests.
5. **DLQ = the human queue** — After 3 attempts (original + 2 retries), the event and its error wait in SQS for 4 days.

---

## Slide 17 - Concept 5: Tests That Prove It

**23 tests — no AWS account needed — fake S3 in memory:**

**13 unit tests (test `service.py`):**

| Test | What it proves |
|------|---------------|
| Happy path → `validated/` | Normal file processed correctly |
| Bad record → quarantine + sidecar | Malformed data routed, not raised |
| Duplicate row → skipped, counted | Same ticket_number twice handled |
| Schema failure → whole file | Renamed header quarantines everything |
| Unreadable / no date → quarantine | Bad encoding, missing date in filename |
| Throttling → `RecoverableError` | Transient AWS errors raise correctly |
| `AccessDenied` → re-raised | Unknown errors propagate to DLQ |
| Same file twice → no-op | Idempotency: manifest check works |

**6 logging tests (test `handler.py`):**

| Test | What it proves |
|------|---------------|
| `correlation_id` on every line | No log line missing the ID |
| `check_logs.py`: CONFORMANT | All lines pass the Day 2 contract checker |
| No payload value in any line | No fare amounts, names, row contents |
| No metadata → minted ID + WARNING | Missing `correlation-id` metadata handled |
| ERROR has `error_type`, no traceback | Error format follows contract |
| Retryable → `file.retry` raised | `RecoverableError` properly handled |

**4 functional tests (the full 42-record pipeline):**

| Test | What it proves |
|------|---------------|
| 42/42 vs `expected_routing.json` | Every record goes to the right zone |
| Manifest `21 + 1 + 19 + 1`, balanced | Counts are correct |
| Zones byte-identical to Day 3 | Lambda output = `classify.py` output |
| Resend file → `quarantine/schema` | Renamed header rejects whole file |

**What is a "FakeS3"?**
Instead of making real S3 API calls in tests, the code uses `FakeS3` — a simple Python dict that behaves like S3. When the code calls `s3.put_object(Bucket="x", Key="y", Body=data)`, FakeS3 stores it in `{"x": {"y": data}}`. When the code reads it back, FakeS3 returns it. No AWS account needed, tests run in milliseconds.

**The five test rules:**
1. Tests are the spec — your assistant writes code; the tests decide if it's right
2. Byte-identical — same rules file → Lambda writes exactly what `classify.py` wrote yesterday
3. Fakes, not mocks — `FakeS3` holds bytes in a dict; tests read what the code wrote
4. Skipped ≠ passed — if the rules file is missing, functional tests are SKIPPED, and the scoreboard says so
5. Progress: `0/23` → `17/23` after Lab 2 → `23/23` after Lab 3

---

## Slide 18 - Lab 2: Build the Service

**Your mission:**

1. Open `day4/prompts/m4-processor-prompt.md`, Part A. Attach the listed files as context.
2. Generate `process_object()`. Read it before pasting: find the error classification logic and the "manifest written last" line.
3. Run the scoreboard. Feed failing TEST NAMES back to the assistant (not your guesses about what's wrong).
4. Stop at unit `13/13` and functional `4/4` (total: `17/23`). Count your loops.

**Stretch:** Ask the assistant to "add retries inside `process_object`". Which non-goal does that break, and what would it do to the DLQ?

**Who:** Pairs — one prompts, one reads the diff.

---

## Slide 19 - Lab 2: Step-by-Step Playbook

**Step 1 — Open prompt Part A with context:**
```bash
code day4/prompts/m4-processor-prompt.md   # Part A
```
Attach these files: `AGENTS.md`, `LOGGING_CONTRACT.md`, `service.py` (the stub with docstring), test files.

**Step 2 — Read before you paste:**
Before pasting the AI's answer into `service.py`, find:
- `TRANSIENT_CODES` — the list of AWS error codes that trigger `RecoverableError`
- `RecoverableError` — the custom exception class
- The line that writes the manifest LAST

If you can't find them, neither will the reviewer.

**Step 3 — Scoreboard:**
```bash
python3 day4/tests/run_tests.py
```
**Expected:** Unit and functional scores rising; logging stays at `0/6` (that's Lab 3).

**Step 4 — Loop on test names:**
```bash
python3 day4/tests/run_tests.py -v
```
Paste the failing test name + last line to the assistant. One failing test per loop — evidence, not opinions.

**Step 5 — Done at 17/23:**
```bash
python3 day4/tests/run_tests.py | tail -1
```
**Expected:** `Day 4: 17/23 tests pass, structure OK → keep going`

**Step 6 — Commit:**
```bash
git add day4 && git commit -m "m4 lab2: $L 17/23, <k> loops" && git push
```

---

## Slide 20 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- Unit `13/13` and functional `4/4`: total `17/23`
- You can point to the EXACT line that writes the manifest last
- Bad data never raises; `SlowDown` raises `RecoverableError`; `AccessDenied` is re-raised
- `zones_byte_identical` test is green
- Pushed, with loop count in the commit message

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `zones_are_byte_identical: source_line` | Header or column order differs from Day 3 | Use `csv.writer` with the same header + flags + `source_line` order |
| `test_same_file_twice: puts grew` | Wrote zones before checking the manifest, or checked wrong pins | Write zones AFTER the idempotency check; compare all 3 SHA256s |
| `test_access_denied: RecoverableError` | Catching `AccessDenied` as transient | Only `TRANSIENT_CODES` or HTTP 5xx are recoverable — re-raise everything else |
| `functional skipped` | `rules/validation_rules.json` missing | Complete Lab 1 copy step first |

---

## Slide 21 - Part 3 Intro: Powertools Logging

**Part 3 covers:**
- Logger anatomy — how to build and use the Powertools Logger
- Default Powertools output vs our contract — what needs to be changed
- Demo 2: the Day 2 checker decides if the output is conformant
- Log levels — what each level means and which log lines go where
- Lab 3: build `handler.py` to get logging `6/6` → total `23/23`

---

## Slide 22 - Concept 6: Powertools Logger Anatomy

**Three calls to know:**

**The logger is built ONCE per container in `log.py`:**
```python
logger = build_logger(CFG.service, CFG.learner_id)
```

**In `handler.py` — the three logging steps:**

```python
logger = build_logger(CFG.service, CFG.learner_id)

@logger.inject_lambda_context(clear_state=True)
def handler(event, context):
    for rec in event["Records"]:
        ...
        logger.set_correlation_id(cid)
        if minted:
            logger.warning("metadata.missing",
                extra={"boundary": "s3->lambda", "key": key})
        logger.info("file.received", extra={
            "boundary": "s3->lambda", "bucket": bucket,
            "key": key, "bytes": size})
```

**The five Powertools concepts:**

| Concept | What it does |
|---------|-------------|
| `@logger.inject_lambda_context(clear_state=True)` | Automatically adds `cold_start` and `memory_limit_mb` to EVERY log line. `clear_state=True` prevents keys from one Lambda invocation leaking into the next. |
| `logger.set_correlation_id(cid)` | Called ONCE per record, before the first log line. Every log line after this carries the same `correlation_id`. |
| `append_keys(...)` | Sets persistent keys for all future log lines in this container: `learner_id`, a default `boundary`. Set in `build_logger()`. |
| `extra={...}` | Per-line keys: identifiers and counts only, from the contract's allow-list. |
| `POWERTOOLS_LOG_LEVEL=INFO` | Set in `template.yaml`. Use `DEBUG` only on your laptop — never in production Lambda. |

**What is `cold_start`?**
When Lambda creates a fresh container to run your function (hasn't been used recently), that's a cold start. `inject_lambda_context` automatically adds `"cold_start": true` to all log lines from that invocation, so you can see it in CloudWatch.

---

## Slide 23 - Concept 7: Default Powertools Output vs the Contract

**Problem:** Powertools produces structured JSON by default — but it uses different key names and includes keys that contain sensitive data (like account IDs in ARNs).

**What `log.py` changes (key renaming and dropping):**

| Powertools default key | Contract key | What happens |
|-----------------------|-------------|-------------|
| `timestamp` (e.g., `"2026-11-24 14:19:59,162+0000"`) | `ts` (e.g., `"2026-11-24T14:19:59.162Z"`) | Renamed, format changed to ISO 8601 with `Z` |
| `location` (e.g., `"h:14"`) | — | **Dropped** (noise) |
| `function_arn` (e.g., `"arn:aws:lambda:...:111122223333:..."`) | — | **Dropped** — contains the 12-digit AWS account ID |
| `function_name`, `function_request_id`, `xray_trace_id` | — | **Dropped** — not in the contract |
| `function_memory_size` (string `"256"`) | `memory_limit_mb` (integer `256`) | Renamed + converted from string to int |
| `exception` (full traceback text) | — | **Dropped** — contains ARNs and exception messages |
| `exception_name` (e.g., `"PermissionError"`) | `error_type` | Renamed |
| `extra={"fare_amount": ...}` (added by your code) | ❌ still fails | Formatter does NOT hide unlisted keys — `check_logs.py` will still catch this |

**The four formatter rules:**

1. **Rename what's useful** — `timestamp → ts`, `function_memory_size → memory_limit_mb`, `exception_name → error_type`
2. **Drop what leaks** — `function_arn` carries the account ID. The traceback carries exception messages and ARNs.
3. **Never hide yours** — The formatter only touches Powertools' own keys. Any key you add with `extra={}` passes through unchanged — if it's not in the contract, `check_logs.py` will fail on it.
4. **Found in rehearsal** — Real Lambda passes memory as the string `"256"`. The test fake now does too. This is a subtle type difference that only appeared when tested against a real Lambda.

---

## Slide 24 - Demo 2: The Checker Decides

**What the instructor shows:**

**Step 1 — Default Powertools output piped to checker:**
```bash
python3 day4/demo/powertools_vs_contract.py default \
  | python3 day2/scripts/check_logs.py
```
**Expected:** `3 non-conformant line(s)` — including the ARN with the account ID in the ERROR line's exception field.

**Step 2 — Read the error line aloud:**
```
"exception":"Traceback … Access Denied for arn:aws:s3:::accelya-m4-demo-…"
```
An ARN with an account ID in a log file — leaked. This is what `log.py` must drop.

**Step 3 — Shaped output (through `log.py`) piped to checker:**
```bash
python3 day4/demo/powertools_vs_contract.py contract \
  | python3 day2/scripts/check_logs.py
```
**Expected:** `CONFORMANT`

**Step 4 — Same ERROR line, shaped:**
```json
{"level":"ERROR", ..., "message":"file.failed", "error_type":"PermissionError"}
```
The class name (`PermissionError`) — no message, no traceback, no ARNs.

**Step 5 — Add a payload key:**
```bash
python3 day4/demo/powertools_vs_contract.py leak \
  | python3 day2/scripts/check_logs.py
```
**Expected:** `✗ fare_amount is not in the contract` — the formatter does NOT hide it. The checker still catches it.

**The lesson:** A library gives structure. The contract gives meaning. Check the output, not the promise.

---

## Slide 25 - Concept 8: Log Levels, Used on Purpose

**A log level is a PROMISE about what the reader must do:**

| Level | Means | Our log lines |
|-------|-------|--------------|
| `DEBUG` | Local diagnosis only — OFF in Lambda | `rules.loaded` |
| `INFO` | A boundary was crossed or an outcome occurred | `file.received`, `zone.written`, `file.processed`, `file.already_processed` |
| `WARNING` | Degraded but handled — no one is paged | `metadata.missing`, `file.quarantined`, `file.missing`, `file.ignored` |
| `ERROR` | The failure path — `error_type` required — someone is paged | `file.retry` (RecoverableError), `file.failed` (class name), `manifest.unbalanced` |

**What NEVER appears at any level:**
- A CSV row
- A field value (PNR, fare class, airline code)
- A fare amount
- A passenger name
- An exception message (the text of the error)

**The five level rules:**

1. **INFO tells the story** — One file: received → zones written → processed. Seven lines total for 42 records. INFO is for outcomes.
2. **WARNING = handled** — A quarantined file is the pipeline WORKING CORRECTLY. No one needs to be woken up. Use WARNING, not ERROR.
3. **ERROR = act** — Something raised an exception. It will retry, may reach the DLQ. Someone needs to look.
4. **Counts, not rows** — Log `record_count` per zone (a number), never the records themselves.
5. **Level is config** — `POWERTOOLS_LOG_LEVEL` is set in `template.yaml`. Changing it requires a re-deploy, not a code edit.

---

## Slide 26 - Lab 3: Build the Handler

**Your mission:**

1. Prompt Part B. Attach: `handler.py` (stub), `log.py`, `test_logging.py`, `LOGGING_CONTRACT.md`.
2. Generate `handler()`. Check for: the decorator (`@logger.inject_lambda_context`), `set_correlation_id` before the first log line, and NO `logger.exception` calls.
3. Run the scoreboard to `23/23 → READY TO DEPLOY`.
4. Read one line from the logging test aloud: which keys are present, and why each is allowed by the contract.

**Stretch:** Change one `extra=` parameter to log a PNR's fare. Which test fails first: the payload test or the contract checker?

**Who:** Pairs — swap roles from Lab 2.

---

## Slide 27 - Lab 3: Step-by-Step Playbook

**Step 1 — Prompt Part B:**
```bash
code day4/prompts/m4-processor-prompt.md   # Part B
```
Check for: decorator with `clear_state`, `set_correlation_id` before first line, `error_type` on ERROR, NO `logger.exception`.

**Step 2 — Read it:**
Handler must be ≤ 70 code lines. No CSV parsing. No routing logic. No rules loading. Those belong in `service.py`.

**Step 3 — Scoreboard:**
```bash
python3 day4/tests/run_tests.py -v
```
**Expected:** Logging rising from `0/6` to `6/6`.

**Step 4 — Verify the contract:**
```bash
python3 day4/demo/powertools_vs_contract.py contract \
  | python3 day2/scripts/check_logs.py
```
**Expected:** `CONFORMANT`

**Step 5 — Done at 23/23:**
```bash
python3 day4/tests/run_tests.py | tail -1
```
**Expected:** `Day 4: 23/23 tests pass, structure OK → READY TO DEPLOY`

**Step 6 — Commit:**
```bash
git add day4 && git commit -m "m4 lab3: $L handler 23/23" && git push
```

---

## Slide 28 - Lab 3: Checkpoint Before Part 4

**You're ready if:**
- `23/23`, structure OK: `READY TO DEPLOY`
- Every line in the logging test has the uploader's `correlation_id`
- A file with no metadata gets an `m4-…` minted ID and one `WARNING`
- Pushed
- ERROR lines have `error_type` and no traceback

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `AttributeError: 'NoneType' … append_keys` | Two `Logger()` calls with the same service name | Use only the logger from `build_logger()` |
| `correlation_id missing on the first line` | `set_correlation_id()` called after the first log | Move it before `file.received` / `metadata.missing` |
| `test_error_line: 'Traceback' found` | Used `logger.exception()` | Use `logger.error` with `error_type` key instead |
| `handler.py > 70 lines` | Logic crept into handler | Move parsing and routing to `service.py` |

---

## Slide 29 - Part 4 Intro: Deploy & Prove

**Part 4 covers:**
- SAM template anatomy — 5 resources, each a decision you can defend
- Demo 3: an event Lambda can't handle, two retries, the DLQ
- Lab 4: deploy, land the file, verify from S3 and CloudWatch, set log retention
- Lab 5: peer review

---

## Slide 30 - Concept 9: Template Anatomy

**The `day4/template.yaml` creates one stack per learner: `accelya-m4-<id>`**

**Resource 1 — Powertools Layer (pinned version):**
```yaml
PowertoolsLayerArn:
  Default: arn:aws:lambda:us-east-1:017000801446:
           layer:AWSLambdaPowertoolsPythonV3-…:44  # = version 3.41.0
```
- `layer:44` = Powertools 3.41.0, the same version in `requirements.txt`
- **Never use `latest`** — an automatic update could break your function without any code change

**Resource 2 — Processor IAM Role (least privilege):**
```yaml
ProcessorRole:
  s3:GetObject    raw/* manifests/*
  s3:ListBucket   prefix raw/* manifests/*
  s3:PutObject    validated/* quarantine/* manifests/*
  # never raw/
```
- Can READ from `raw/` and `manifests/`
- Can WRITE to `validated/`, `quarantine/`, `manifests/`
- Cannot write to `raw/` — prevents the Lambda from overwriting the original evidence, even if there's a bug
- `s3:ListBucket` is needed: without it, checking for a missing manifest returns `403 AccessDenied` instead of `404 Not Found` — which would look like a permissions error when it isn't

**Resource 3 — CloudWatch Log Group (with retention):**
```yaml
ProcessorLogGroup:
  RetentionInDays: 14   # Lab 4 adds this
```
As shipped: `Never Expire`. Lab 4 adds `RetentionInDays: 14` by redeploy. Without this, logs accumulate forever and you pay for storage indefinitely.

**Resource 4 — Lambda Function:**
```yaml
ProcessorFunction:
  DeadLetterQueue: {Type: SQS, ...}
  EventInvokeConfig: {MaximumRetryAttempts: 2}
  Events: S3 ObjectCreated, prefix raw/
```
- `DeadLetterQueue` — After 2 retries, the failed event goes to an SQS queue
- `MaximumRetryAttempts: 2` — Total of 3 attempts (original + 2 retries)
- `Events: S3 ObjectCreated, prefix raw/` — Same trigger as Day 1

**The five template decisions:**

1. **Pinned layer** — Layer 44 = Powertools 3.41.0 = same as `requirements.txt`
2. **Write never `raw/`** — The IAM role physically cannot overwrite evidence, even with a bug
3. **`ListBucket`, scoped** — Without it, a missing manifest is 403, not 404 — misleading
4. **Retention is a setting** — As shipped: Never Expire. Lab 4: 14 days, changed by redeploy
5. **DLQ for async** — 2 retries, then the event and its error wait 4 days in SQS

---

## Slide 31 - Demo 3: Retries + DLQ

**What the instructor shows (invocation triggered during Lab 3, results visible now):**

**Step 1 — Load environment variables:**
```bash
source day4/scripts/env.sh $L
```
Prints: `S` (stack name), `B` (bucket), `FN` (function name), `LG` (log group), `Q` (DLQ URL).

**Step 2 — Build an event for a bucket we can't read:**
```bash
python3 day3/scripts/s3_event.py \
  --bucket accelya-m4-$L-not-mine \
  --key raw/ticket_issue_AI_2026-11-25.csv \
  --etag 0 --size 2964 > /tmp/bad.json
```
Creates a valid S3 event JSON — but pointing at a bucket that doesn't exist or that this Lambda can't read.

**Step 3 — Invoke Lambda with that fake event:**
```bash
aws lambda invoke --function-name $FN \
  --invocation-type Event \
  --cli-binary-format raw-in-base64-out \
  --payload file:///tmp/bad.json /dev/null
```
- `--invocation-type Event` — Async invocation (fires and forgets)
- **Expected:** HTTP 202 (accepted). Retries take ~3 min, so they should be done by now.

**Step 4 — See the three attempts in CloudWatch:**
```bash
aws logs tail $LG --since 30m --format short | grep '"level":"ERROR"'
```
**Expected:** Three ERROR lines at: `+0 s`, `+57 s`, `+3 m 11 s` — all `NoSuchBucket`.

**Step 5 — Full log stream through the checker:**
```bash
aws logs tail $LG --since 30m --format short | python3 day2/scripts/check_logs.py
```
**Expected:** Not fully conformant — Lambda's own traceback lines (written by the Lambda runtime, not your code) don't follow the contract. Your code's lines: clean.

**Step 6 — Read the DLQ:**
```bash
aws sqs receive-message --queue-url <Q url> --message-attribute-names All
```
**Expected:** The original S3 event + error text + the Lambda Request ID. No ticket data — no PNRs, fares, or passenger information.

---

## Slide 32 - Lab 4: Deploy, Land, Verify

**Your mission:**

1. Standard sandbox, proven with `sts`. Deploy with SAM.
2. Land the 42-record file (d4-001); read the manifest from S3.
3. Check logs against the contract; count your ID's lines.
4. Same file again (d4-002) → no-op. Then the resend file with no metadata.
5. Set retention: `null → 14` by redeploy. Clean up and push.

**Stretch:** Upload a file named `tickets.csv` (no date in the filename). Where does it go, and which log line tells you?

---

## Slide 33 - Lab 4: Step-by-Step Playbook

**Step 1 — Account, env, deploy:**
```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account
source day4/scripts/env.sh $L && (cd day4 && sam build && sam deploy ...)
```
**Expected:** Sandbox account number, then `CREATE_COMPLETE`.

**What `sam deploy` creates:**
- S3 bucket (`accelya-m4-<you>`) with event notification
- Lambda function (`accelya-m4-<you>-processor`) with Powertools layer
- SQS Dead Letter Queue
- IAM Role (`ProcessorRole`) with scoped permissions
- CloudWatch Log Group

**Step 2 — Land the file, read the manifest:**
```bash
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv s3://$B/raw/ \
  --metadata correlation-id=$L-d4-001
aws s3 cp s3://$B/manifests/business_date=2026-11-25/\
ticket_issue_AI_2026-11-25.csv.manifest.json - | python3 -c ...
```
- Uploads the same synthetic file used all week to `raw/` — this triggers the Lambda
- Reads the manifest back from `s3://$B/manifests/`

**Expected:** `42  21  1  1  {…19 by reason}  balanced: True`

**Step 3 — Logs: contract check and ID count:**
```bash
aws logs tail $LG --since 15m --format short | python3 day2/scripts/check_logs.py
... | grep "$L-d4-001" | grep -c '"message"'
```
**Expected:** `7 lines · CONFORMANT`. Your ID appears on exactly 7 application log lines.

**Step 4 — Same file again (d4-002):**
```bash
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv s3://$B/raw/ \
  --metadata correlation-id=$L-d4-002
```
**Expected:** `file.already_processed` in the logs. Nothing written to S3 zones.

**Step 5 — Resend file, no metadata:**
```bash
aws s3 cp day3/data/ticket_issue_AI_2026-11-25_resend.csv s3://$B/raw/
```
**Expected:** An auto-minted `m4-…` ID in the logs, `metadata.missing` WARNING, then → `quarantine/schema/` (renamed header rejects whole file).

**Step 6 — Check and set retention, then clean up:**
```bash
aws logs describe-log-groups --log-group-name-prefix $LG --query ...
# shows RetentionInDays: null
# edit template.yaml: RetentionInDays: 14
# redeploy
# shows RetentionInDays: 14
bash day4/scripts/cleanup_day4.sh $L
```
**Expected:** `null → 14`. Cleanup: no left-overs.

---

## Slide 34 - Lab 4: Checkpoint Before Lab 5

**You're ready if:**
- Manifest from S3: `42 = 21 + 1 + 19 + 1`, `balanced: true`
- `check_logs.py` on deployed logs: `CONFORMANT`
- Your `d4-001` ID is on every application line (7 lines)
- `d4-002` was a no-op; resend went to `quarantine/schema` with minted ID
- Retention: `null` before, `14` after; cleanup printed no left-overs

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `Manifest NoSuchKey` right after upload | S3 notifications can take a minute | Wait, then run the command again |
| `AccessDenied on manifests/` in logs | Role missing `s3:ListBucket` | Without it, a missing key returns 403 instead of 404 |
| `Requires capabilities: CAPABILITY_NAMED_IAM` | New terminal, `$F` not set | Re-run `source day4/scripts/env.sh $L` |
| `'memory_limit_mb' must be an int` | Old `log.py` | Lambda passes memory as string "256". Pull main and redeploy. |

---

## Slide 35 - Lab 5: Peer Review Against the Contract

**Your mission:**

1. Copy `day4/reviews/m4-review.template.md` to `m4-review-<you>.md`
2. Review a neighbour's branch with `docs/HITL_REVIEW_TEMPLATE.md`: 5 dimensions, scored (0–3 each)
3. Paste the evidence: scoreboard output, `check_logs.py` result, retention value, manifest numbers. Don't summarise — paste exact output.
4. Answer the four code questions. Write one verdict and one most-important fix.

**Stretch:** Find one log call in their `service.py` whose value could become a payload if the code changed. Write the test that would catch it.

**Who:** Pairs — review each other.

---

## Slide 36 - Review: Anti-Patterns

**Five things the review checklist will catch from today:**

---

**Anti-pattern 01 — Retrying bad data**

| What happened | What to do instead |
|---------------|--------------------|
| `raise` on a malformed row or a renamed header — Lambda retries it | Route it to quarantine with a reason. Retries can't fix malformed data. |

---

**Anti-pattern 02 — Swallowing the unknown**

| What happened | What to do instead |
|---------------|--------------------|
| `except Exception: log and return` — the error disappears | Log `ERROR` with `error_type` and **re-raise**: the DLQ is for humans |

---

**Anti-pattern 03 — Hiding a leak**

| What happened | What to do instead |
|---------------|--------------------|
| A formatter that drops keys it doesn't recognise — payload keys silently disappear | Rename only Powertools' own keys. Let `check_logs.py` catch anything else. |

---

**Anti-pattern 04 — Logging the exception**

| What happened | What to do instead |
|---------------|--------------------|
| `logger.exception(...)` on the failure path — logs the full traceback with ARNs and messages | `logger.error(msg, extra={"error_type": type(e).__name__})`. Lambda logs the re-raise itself. |

---

**Anti-pattern 05 — Never Expire log retention**

| What happened | What to do instead |
|---------------|--------------------|
| Log group left at the default (Never Expire) | Add `RetentionInDays` in `template.yaml`, proven with `describe-log-groups` |

---

## Slide 37 - Review: Before You Leave the Room

**Final checklist:**
- Lab 1: rules in the package, structure `13/13`
- Lab 2 + 3: `23/23` pushed
- Lab 4: deployed, verified, retention 14, cleaned up
- Lab 5: your review of a neighbour pushed
- End the sandbox

```bash
python3 day4/tests/run_tests.py | tail -1
# Expected: Day 4: 23/23 tests pass, structure OK

bash day4/scripts/cleanup_day4.sh $L
# Expected: Left-overs check (should print nothing): Done.

git status   # nothing unpushed
```

**Note:** Only Lab 4 deploys. The cleanup script empties the bucket, deletes the stack and its log group.

---

## Slide 38 - Day 4 → Day 5

**Tomorrow: From `validated/` to a table you can query**

Today's `validated/` folder holds CSV files in S3. Day 5 adds a container job, converts to Parquet, catalogs it with AWS Glue, and makes it queryable with Athena.

| What | What it means |
|------|---------------|
| **WE CHOOSE** | Lambda, Fargate, or Glue — a decision table on duration, size, dependencies, and cost shape |
| **WE CONTAINERISE** | A Dockerfile, ECR (image registry), a task role, logs to the same contract |
| **WE QUERY** | `validated/` → `curated/` by `settlement_date` and `airline_code` using Parquet + Athena |

**Important:** No bucket survives tonight. Day 5 redeploys your Day 4 branch and re-lands the same file (~3 min), so `validated/` is rebuilt from code — not from yesterday's S3 data.

**What is ECR?**
Elastic Container Registry — AWS's private Docker image storage. Like Docker Hub, but private and inside AWS. Your container image is built, pushed to ECR, and ECS pulls it from there to run.

**What is Athena?**
Amazon Athena is a serverless SQL query service that runs queries directly against files stored in S3 — no database to manage. You write SQL, Athena reads the Parquet files in `curated/`, and returns results. You pay per TB of data scanned.

---

## Slide 39 - Day 4: Wrapped

**Summary of what you accomplished today:**

**You Structured:**
- Six files, one job each, and a script that enforces it (`check_structure.py`)
- Config from environment variables only — same ZIP runs anywhere

**You Classified:**
- Bad data routed to quarantine (never raised)
- Transient AWS errors raise `RecoverableError` (retried)
- Unknown failures re-raised and sent to the DLQ (a human sees them)

**You Proved:**
- 23 tests: unit + logging + functional
- Byte-for-byte identical output with Day 3's `classify.py`
- `CONFORMANT` logs from a deployed Lambda, verified with Day 2's checker

**Core principle of Day 4:**
_"Rules in production. Proven, not assumed."_
- Yesterday's design and rules → today's deployed, tested Lambda
- Tests prove correctness; the checker proves compliance; the DLQ catches the rest

**Next:** Day 5 — Containerised Batch, Transformation & Cataloguing · Fri 09:30

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Lambda Powertools** | AWS Python library for structured logging, tracing, and metrics in Lambda functions |
| **`inject_lambda_context`** | Powertools decorator that adds `cold_start` and `memory_limit_mb` to every log line |
| **`set_correlation_id`** | Powertools call that attaches a tracking ID to every subsequent log line |
| **`append_keys`** | Powertools call that adds persistent keys (like `learner_id`) to all future log lines |
| **`extra={}`** | Per-log-line keys passed to Powertools — must be on the contract allow-list |
| **check_structure.py** | Script that enforces the module tree and coding standards — fails the build if violated |
| **run_tests.py** | The test scoreboard — shows how many of 23 tests pass |
| **FakeS3** | An in-memory Python dict that behaves like S3 — no AWS account needed for tests |
| **RecoverableError** | Custom exception meaning "Lambda should retry this" — raised for transient AWS errors |
| **DLQ (Dead Letter Queue)** | SQS queue where failed events go after all retries are exhausted — humans investigate |
| **Poison file** | A file that always fails — if retried, it cycles forever; must be quarantined instead |
| **TRANSIENT_CODES** | List of AWS error codes that are worth retrying (SlowDown, 5xx, throttles) |
| **Manifest-last** | Writing the manifest as the final step makes processing idempotent — if crash mid-way, retry starts fresh |
| **Idempotency check** | Comparing source, rules, and ref-data SHA256s to decide if a file was already processed |
| **`s3:ListBucket`** | IAM permission needed to check if a key exists — without it, a missing key returns 403 (error) instead of 404 (not found) |
| **Layer (Lambda)** | A versioned package of libraries/dependencies shared across Lambda functions |
| **Pinned layer** | Using a specific layer version (e.g., `:44`) instead of `latest` — prevents surprise breakage |
| **`RetentionInDays`** | CloudWatch log group setting — how many days to keep logs before auto-deleting |
| **Never Expire** | The default CloudWatch retention — logs are kept forever and billed indefinitely |
| **`sam build`** | Packages Lambda code and dependencies into a deployment artifact |
| **`sam deploy`** | Creates or updates a CloudFormation stack with all resources in `template.yaml` |
| **`git show <branch>:<path>`** | Reads a file from a specific Git branch WITHOUT switching branches |
| **`config.py`** | The only file that reads `os.environ` — all other files receive config as a parameter |
| **Fail fast** | Raising an error at startup (cold start) rather than mid-processing — easier to diagnose |
| **`logger.exception()`** | Powertools/Python method that logs the full traceback — NEVER use it in this project |
| **`logger.error()`** | Log an error with `error_type` key — logs the class name without the traceback |
| **`error_type`** | The name of the exception class (e.g., `PermissionError`) — required on all ERROR log lines |
| **`memory_limit_mb`** | The Lambda's configured memory, included in every log line by Powertools |
| **Parquet** | Compressed, column-oriented file format — efficient for analytics queries |
| **Athena** | AWS serverless SQL service — queries files directly in S3, no database needed |
| **ECR** | Elastic Container Registry — AWS private Docker image storage |
| **Fargate** | AWS container running service — between Lambda (small) and Glue (big) for compute needs |
| **`describe-log-groups`** | AWS CLI command to show CloudWatch log group settings including retention |
| **`--invocation-type Event`** | Async Lambda invoke — caller doesn't wait; returns HTTP 202 immediately |
| **`MaximumRetryAttempts: 2`** | SAM setting for async Lambda — retry failed invocations 2 more times (3 total) |
| **`sqs receive-message`** | AWS CLI command to read messages from an SQS queue (like the DLQ) |
| **`cold_start`** | First Lambda invocation after idle — container is newly created; slightly slower |
| **`clear_state`** | Powertools option on the decorator — prevents log keys from one invocation leaking into the next |
| **byte-identical** | The Lambda writes the EXACT same bytes to S3 as `classify.py` wrote to disk |
| **sidecar file** | A companion file written alongside a quarantined record — says which rule failed and why |
