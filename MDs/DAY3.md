# DAY 3 - Module 3: Agentic Development Using AWS
### Topic: Batch Pipeline Design — Zones, Rules & a BRD
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Wed 25 Nov, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 3 is about:**

Today is a **design day** — no code is written until the design is proven on real data first. The focus is on deciding WHERE every ticket record goes and WHY, before anyone writes any processing code.

Three things happen today:

1. **Zone model** — Design the S3 folder structure (zones) that the pipeline writes to, and what each zone promises about the data inside it
2. **Validation rules** — Design all the checks a ticket record must pass, what happens when it fails, and express those rules as a JSON file a program can run
3. **BRD** — Write a Business Requirements Document: Bedrock drafts it, you review and revise it, and a human finishes it

**Key details:**
- **1 deploy (Lab 1)** — The Day 1 stack is redeployed so you can test S3 triggers
- **3 demos · 4 labs**
- **The batch file** (`ticket_issue_AI_2026-11-25.csv`) and all reference data are **synthetic** (fake)

---

## Slide 2 - Day 2 → Day 3 Transition

**How today connects to yesterday:**

| Yesterday | Today |
|-----------|-------|
| `refund_rules.json` drove the handler — rules as data | Validation rules are also data, in `validation_rules.json`, and a script proves them against an answer key |
| The harness scored your code against test cases | `--check` scores your routing against an answer key (42 records, 42 expected outcomes) |
| AI drafted code, humans reviewed it | Today AI drafts a BRD — you review and score it, revise it, and finish it by hand |

**Setup:** Pull latest `main` — it has the `day3/` folder.

---

## Slide 3 - The Story So Far

**The continuous story across all 10 days:**

| Day | What happened |
|-----|---------------|
| Day 1 | Air Meridian's agency uploaded `ticket_issue_AI_<date>.csv` into S3 `raw/`. A Lambda ran and counted the rows. |
| Day 2 | Every log line now carries a `correlation_id` and never logs passenger data. |
| Day 3 (today) | The same file has 42 records. 20 of them are wrong in different ways. Today we decide: which records go to settlement, which wait in quarantine, which are skipped — and we write the rules that make those decisions. |

**What is "settlement"?**
In the airline industry, settlement is the process of calculating and paying money between airlines, travel agencies, and other parties. Getting a ticket record to settlement means it's clean, valid, and ready to be paid.

---

## Slide 4 - By 13:30 You Will Be Able To

**Six things you'll accomplish today:**

| # | Task | Plain-English meaning |
|---|------|-----------------------|
| 01 | Explain the zone model | Understand how `raw/` branches to `validated/` or `quarantine/`, and how `curated/` follows later |
| 02 | Read an S3 trigger | Understand the prefix filter, async retry behaviour, and the difference between a duplicate delivery and a resend |
| 03 | Design validation rules | Write rules for airline code, fare class, OD pair, fare amount, PNR, and issue date — by category and route |
| 04 | Prove the routing | Express rules as JSON, classify all 42 records, check against an answer key, write a balanced manifest |
| 05 | Choose Lambda or Glue | Decide which AWS compute service to use based on file size, run time, and cost — not habit |
| 06 | Draft and review a BRD | Use Bedrock to draft it, score it, revise it, and finish it to a passing score |

---

## Slide 5 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity | Coverage |
|------|----------|----------|
| 09:30 | Sync and set up | Pull main, day3 branch, venv, standard sandbox for Lab 1 |
| 09:45 | Part 1: Zones & Triggers | Zone model, S3→Lambda async, Demo 1, Lab 1 |
| 10:40 | Part 2: Validation Design | Five layers, six areas, Lab 2 on paper |
| 11:25 | Break | 15 minutes |
| 11:40 | Part 3: Rules as Data | Routing decisions, Demo 2, Lab 3 to 42/42 |
| 12:35 | Part 4: Audit & BRD | Lambda vs Glue, four repeat cases, Demo 3, Lab 4, wrap |

---

## Slide 6 - Lab 0: Sync Setup

**Goal:** Get today's environment ready.

---

### Step 1 — Activate venv and set your ID

```bash
source .venv/bin/activate && pip install -q -r requirements.txt
source day1/scripts/env.sh priya
```

**Expected:** `L=priya` and `B` (bucket name) printed. On Windows: `.venv\Scripts\activate`

---

### Step 2 — Push Day 2 work, switch to main

```bash
git add day2 && git commit -m "m2: $L" && git push
git checkout main && git pull
```

**Expected:** `main` now has `day3/` folder.

---

### Step 3 — Create today's branch

```bash
git checkout -b day3-$L
```

**Expected:** `Switched to a new branch 'day3-<you>'`

---

### Step 4 — Open the labs file

```bash
code day3/LABS.md
```

This file has every command for Labs 0–4 in order — copy from here during labs.

---

### Step 5 — Prove the classifier works

```bash
python3 day3/tests/test_classify.py
```

**What is `test_classify.py`?**
A self-test script for the classifier tool. Like running a quick diagnostic before using a machine.

**Expected:** `classify self-test: OK (23 checks)`

---

### Step 6 — Meet the ticket file

```bash
head -3 day3/data/ticket_issue_AI_2026-11-25.csv
wc -l day3/data/ticket_issue_AI_2026-11-25.csv
```

- `head -3` — Shows the first 3 lines of the file (header + 2 records)
- `wc -l` — Counts total lines

**What is this file?**
`ticket_issue_AI_2026-11-25.csv` — a synthetic CSV file from "Air Meridian" airline (AI code), dated 25 Nov 2026, containing 42 ticket records. This is the SAME file you landed in S3 on Day 1 (a different date version). Today you classify all 42 records.

**Expected:** `43 lines: a header and 42 synthetic records`

---

## Slide 7 - Part 1 Intro: Zones & Triggers

**Part 1 covers:**
- The zone model — what each S3 folder promises about the data it holds
- S3 → Lambda async trigger behaviour — retries, duplicates, filters
- Demo 1: land the file, miss the filter, replay a duplicate, test a resend
- Lab 1: land the file and fill the zone table

---

## Slide 8 - Concept 1: The Zone Model

**What is a "zone"?**
A zone is an S3 folder (prefix) with strict rules about WHO can write to it, WHO can read it, and WHAT is guaranteed about the data inside. Zones make it safe to rerun the pipeline, audit past results, and debug issues.

**The four zones and what each promises:**

---

**Zone 1 — `raw/`**
- **What it holds:** The file EXACTLY as received from the agency — never modified
- **Who writes:** The agency upload (or the `aws s3 cp` command)
- **Who reads:** The validator Lambda (read-only)
- **Promise:** "This is the original. If we made a mistake, we rerun from here."
- **Real-world analogy:** Like keeping the original signed contract in a locked drawer — you never write on it, only make copies to work with.

---

**Zone 2 — `validated/`**
- **What it holds:** Records that passed all validation rules (22 rows = 21 clean + 1 flagged)
- **Who writes:** The validator Lambda
- **Promise:** "No quarantine rule failed. Flagged rows are included but carry a warning note — they are settled, not held."
- **Important:** A "flagged" row is NOT quarantined. It's valid but has a note (e.g., the ticket was filed 56 days ago — late, but still valid).

---

**Zone 3 — `quarantine/<reason>/`**
- **What it holds:** 19 records that failed validation — split by REASON
- **Example sub-folders:** `quarantine/format/`, `quarantine/referential/`, `quarantine/business/`
- **A "sidecar" file** is written alongside each quarantined record saying WHICH rule failed and WHICH line
- **Restricted access:** Holds passenger data (PNRs), so access is controlled
- **Promise:** "Every record here failed for a named reason. Fix the rule or the source, then rerun."

---

**Zone 4 — `curated/`**
- **What it holds:** Reporting-ready, aggregated data (built on Day 5)
- **Who writes:** The curator (Day 5)
- **Who reads:** Athena (AWS query service) for reporting
- **Promise:** "Only from `validated/`. Never from `raw/` or `quarantine/`."
- **Built on:** Day 5 of the course

---

**The numbers for today's file:**
```
42 records in
= 21 clean (validated/)
+ 1 flagged (validated/ with a warning)
+ 19 quarantined (quarantine/<reason>/)
+ 1 duplicate skipped (not written anywhere, counted in the manifest)
─────────
= 42 total ✓  (every record is accounted for)
```

**The 5 key rules of the zone model:**
1. `raw/` is evidence — keep it exactly as received
2. `validated/` is a contract — only records where no quarantine rule failed
3. `quarantine/` has reasons — one sub-folder per failure reason
4. `curated/` comes after — built only from `validated/`, never raw
5. Nothing disappears — every record is in exactly one outcome

---

## Slide 9 - Concept 2: File-Driven Triggers (S3 → Lambda, Async)

**What happens when a file is uploaded:**

```
Agency runs: aws s3 cp ... → S3 (upload is SYNC — agency waits for the upload to finish)
                                 ↓
            S3 fires ObjectCreated event (this is ASYNC — S3 does not wait for Lambda)
                                 ↓
                   Filter check: is the key prefix raw/ ?
                        Yes → Lambda is invoked
                        No  → Event ignored (no Lambda call)
                                 ↓
                    Lambda writes logs to CloudWatch:
                    {"message": "file.received", "record_count": 42}
```

**Key behaviours of S3 → Lambda (Async):**

| Behaviour | Detail |
|-----------|--------|
| **Filter = first routing rule** | Only files uploaded under `raw/` trigger the Lambda. Files at the bucket root do NOT. Writing outputs back under `raw/` would create an infinite loop — that's why outputs go to `validated/` and `quarantine/`. |
| **Async** | S3 fires the event and immediately moves on. The Lambda runs independently — S3 never knows if Lambda succeeded. |
| **Retries** | Function errors: Lambda is invoked 2 more times. Throttles and system errors: retried for up to 6 hours. |
| **At-least-once delivery** | Rarely, S3 fires the same event twice. This is called a **duplicate delivery**. |
| **Duplicate ≠ Resend** | A duplicate delivery = same event fired twice by S3 (no new upload). A resend = you upload the same file again (new upload, new event). Both reach Lambda; the fix is different. |
| **Idempotency key** | Use `key + versionId` (or a SHA256 hash) to skip work already done — if you've already processed this exact file, don't process it again. |
| **Payload** | S3 only sends metadata in the event: bucket name, object key, file size, ETag. The Lambda reads the actual file content separately via `s3:GetObject`. |

**What is an ETag?**
ETag = Entity Tag. A fingerprint/checksum of a file's content. If the content changes, the ETag changes. If you re-upload the same bytes, the ETag stays the same. Used to detect "did this file actually change?"

**What is "at-least-once delivery"?**
A delivery guarantee that says: "The message WILL be delivered — but maybe more than once." The system guarantees you won't miss it, but can't guarantee exactly once. This is why idempotency matters.

---

## Slide 10 - Demo 1: Land the File, Test the Trigger

**What the instructor shows:**

**Step 1 — Prove the account:**
```bash
export AWS_PROFILE=accelya
K=raw/ticket_issue_AI_2026-11-25.csv
aws sts get-caller-identity --query Account --output text
```
- `export AWS_PROFILE=accelya` — Sets the standard (not AI) sandbox profile for all future commands
- `K=raw/...` — Saves the S3 key as a variable for reuse
- Expected: The AWS account number shown in Pluralsight

**Step 2 — Land the file (d3-001), note ETag:**
```bash
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv s3://$B/raw/ \
  --metadata correlation-id=$L-d3-001
aws s3api head-object --bucket $B --key $K --query ETag --output text
```
- Uploads `ticket_issue_AI_2026-11-25.csv` to `s3://$B/raw/` — the same bucket from Day 1
- `--metadata correlation-id=$L-d3-001` — Tags this upload with a tracking ID
- `head-object` — Gets metadata about the uploaded file (including ETag)
- **Expected:** Tail log → 1 `file.received` line, `record_count: 42`, correlation ID `$L-d3-001`

**Step 3 — Upload to bucket root (d3-002):**
```bash
aws s3api get-bucket-notification-configuration --bucket $B  # check the filter
aws s3 cp <file> s3://$B/ --metadata correlation-id=$L-d3-002
```
- `get-bucket-notification-configuration` — Shows what S3 event triggers are configured (confirms the `raw/` prefix filter)
- Uploads to the **bucket root** (no `raw/` prefix)
- **Expected:** No `file.received` log line after 60 seconds — the filter blocked it

**Step 4 — Simulate a duplicate delivery:**
```bash
python3 day3/scripts/s3_event.py --bucket $B --key $K > day3/outputs/s3_event.json
aws lambda invoke --function-name accelya-m1-$L-ingest --invocation-type Event ...
```
- `s3_event.py` — Builds a fake S3 event JSON (the same event S3 would have sent when d3-001 was uploaded)
- `aws lambda invoke --invocation-type Event` — Invokes the Lambda directly with that fake event (asynchronously)
- This simulates S3 sending the same event a SECOND time

**Expected:** Tail log → `$L-d3-001` now appears 2 times total (original upload + 1 replay)

**Step 5 — Resend the file (d3-003), note ETag:**
```bash
aws s3 cp day3/data/ticket_issue_AI_2026-11-25.csv s3://$B/raw/ \
  --metadata correlation-id=$L-d3-003
aws s3api head-object --bucket $B --key $K --query ETag --output text
```
This is a fresh upload with a new correlation ID.

**Expected:** New `file.received` log line with `$L-d3-003`. ETag 2 = ETag 1 (same file bytes, same fingerprint).

**The lesson:**
- **Duplicate delivery:** Same event ID, same correlation ID, same ETag. Lambda was called twice with the same S3 event.
- **Resend:** New correlation ID, new event, same ETag (same file content). Both would be processed unless you check for idempotency.
- Without idempotency, the same ticket records would be processed (and potentially settled) twice.

---

## Slide 11 - Lab 1: Your Mission

**Your mission:**

1. Prove the standard sandbox account, then redeploy the Day 1 stack
2. Land the file (d3-001) in `raw/`, then try uploading to the bucket root (d3-002)
3. Replay the event once (simulated duplicate), then upload again as a resend (d3-003)
4. Fill the zone table, run the cleanup script, push

**Expected counts:**
- `d3-001` → 2 log lines (1 from upload + 1 from replay)
- `d3-002` → 0 log lines (filtered out)
- `d3-003` → 1 log line (new upload)

**Stretch:** Our bucket has no versioning — the resend overwrote `raw/`. Which two settings keep the original? (Answer: **S3 Versioning** and **Object Lock**)

---

## Slide 12 - Lab 1: Step-by-Step Playbook

**Step 1 — Prove the account, deploy:**
```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account
source day1/scripts/env.sh $L && (cd day1 && sam build && sam deploy ...)
```
**Expected:** The Pluralsight account number, then `CREATE_COMPLETE`

**What `sam deploy` creates (same as Day 1):**
- S3 bucket (`accelya-m1-<you>`)
- Lambda function (`accelya-m1-<you>-ingest`)
- CloudWatch log group
- IAM roles (`ingest-role`, `reader-role`)
- S3 event notification (triggers Lambda on `raw/` uploads)

**Step 2 — Copy the evidence template:**
```bash
cp day3/reviews/m3-lab1.template.md day3/reviews/m3-lab1-$L.md
K=raw/ticket_issue_AI_2026-11-25.csv
```
Fill it in as you go — capture ETag values and log line counts.

**Step 3 — Land (d3-001) and root upload (d3-002):**
```bash
aws s3 cp <file> s3://$B/raw/ --metadata correlation-id=$L-d3-001
aws s3 cp <file> s3://$B/ --metadata correlation-id=$L-d3-002
```
**Expected:** ETag 1 noted. `d3-001` → 1 log line. `d3-002` → 0 log lines.

**Step 4 — Duplicate delivery + resend:**
```bash
python3 day3/scripts/s3_event.py ... ; aws lambda invoke ...
aws s3 cp <file> s3://$B/raw/ --metadata correlation-id=$L-d3-003
```
**Expected:** `d3-001` → 2 total (upload + 1 replay). `d3-003` → 1. ETag 2 noted.

**Step 5 — Clean up:**
```bash
bash day1/scripts/cleanup_day1.sh $L
```
**Expected:** Left-overs check prints nothing.

**Step 6 — Commit and push:**
```bash
git add day3/reviews && git commit -m "m3 lab1: $L"
git push -u origin day3-$L
```

---

## Slide 13 - Lab 1: Checkpoint Before Part 2

**You're ready if:**
- Counts: `d3-001`=2, `d3-002`=0, `d3-003`=1
- The filter shows prefix `raw/`; you can explain which was the simulated duplicate
- Both ETags written down and you can explain what the same ETag means (same file content)
- A zone table with a reason for each zone
- Cleanup script left-overs check is empty

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `Requires capabilities: [CAPABILITY_NAMED_IAM]` | New terminal, `$F` not set | Re-run `source day1/scripts/env.sh $L` |
| No `file.received` line yet | S3 notifications can be slow | Wait a minute, tail again, filter by your ID |
| Stack/bucket already exists | Yesterday's cleanup didn't run | Run `bash day1/scripts/cleanup_day1.sh $L`, then deploy |
| `AccessDenied` / wrong account | Wrong profile active | Run `aws sts get-caller-identity`, then `export AWS_PROFILE=accelya` |

---

## Slide 14 - Part 2 Intro: Validation Design

**Part 2 covers:**
- Five layers of validation — the right order to run checks
- Six areas of data quality in today's ticket file
- Lab 2: design the full rule table on paper before writing any JSON

**Key principle:** Rules on paper first. Name what each rule checks, what kind of failure it is, and where the failing record goes. The file has 20 defects — your design should catch all of them, for the right reason.

---

## Slide 15 - Concept 3: Five Layers of Validation

**Why layers?** Run cheap/broad checks first, stop at the first failure. The reason for failure is written to the quarantine folder — it tells whoever reads it exactly what to fix.

**The five layers (run in this order):**

| Layer | What it checks | On fail → goes to | Example |
|-------|---------------|-------------------|---------|
| **1. File / Schema** | Is the file header exactly as agreed? | `quarantine/schema/` (whole file rejected) | A column was renamed from `airline_code` to `carrier` — rejects the whole file |
| **2. Required** | Are all mandatory fields present? | `quarantine/required/` | A record has no `ticket_number` |
| **3. Format** | Is the shape/format correct? | `quarantine/format/` | PNR is 5 chars instead of 6; date is `12-25` not `2026-12-25` |
| **4. Referential** | Does the value exist in reference data? | `quarantine/referential/` | `airline_code = 'XX'` — not a known airline |
| **5. Business** | Is the value semantically correct? | Various | `BOM-BOM` — origin = destination is not a journey |

**The two special cases (not quarantined):**
- **Late but valid** (`flag`) — Ticket filed 56 days ago: valid money, valid record — write it to `validated/` with a flag note
- **Duplicate** (`skip`) — Same ticket number seen twice in the same file — skip it, count it in the manifest

**Why this order matters:**
- Schema before records: A renamed column would cause EVERY row to fail for the wrong reason
- Format before lookup: Don't look up `'AIR'` in the airline list when `'AIR'` is already 3 characters (wrong format). Catch the format error first.
- Referential = lists: Airline codes, fare classes, airports, currencies come from reference data files — not hard-coded patterns
- Business = meaning: `BOM-BOM` is well-formed, it IS a known airport — but origin = destination makes no travel sense

---

## Slide 16 - The Six Areas in Today's File

**Six categories of data quality issues found in `ticket_issue_AI_2026-11-25.csv`:**

---

**Area 1 — Airline Code**
- **Valid:** `AI` ✓
- **Invalid:** `AIR` ✗ (3 characters), `XX` ✗ (not a contracted airline)
- **Rule:** Exactly 2 characters (letters OR digits — `6E` and `9W` are real IATA codes). Must be a contracted airline in the reference list.

---

**Area 2 — Fare Class**
- **Valid:** `B` ✓
- **Invalid:** `k` ✗ (lowercase), `R` ✗ (not in AI's published fare class list)
- **Rule:** One upper-case letter, AND the letter must be in the specific airline's published fare class list.

---

**Area 3 — OD Pair (Origin-Destination)**
- **Valid:** `BOM-DXB` ✓
- **Invalid:** `BOMDXB` ✗ (no separator), `BOM-BOM` ✗ (same origin and destination)
- **Rule:** Format `AAA-BBB`, both airports must be known, origin must NOT equal destination.

---

**Area 4 — Fare Break (money)**
- **Valid:** `6440.10` ✓
- **Invalid:** `4520.555` ✗ (3 decimal places), `-1200` ✗ (negative amount)
- **Rule:** Exactly 2 decimal places, amount must be above zero, currency must be one we accept (e.g., `INX` is not a real currency).

---

**Area 5 — PNR & Ticket Number**
- **Valid:** `098-...` on Air India ✓
- **Invalid:** `125-...` on Air India ✗ (125 is British Airways' prefix, not AI's)
- **Rule:** PNR = exactly 6 characters. Ticket = airline prefix (3 digits) + `-` + 10 digits. The prefix MUST belong to the issuing airline.

---

**Area 6 — Issue Date**
- **Valid:** `2026-11-25` ✓ (ISO format, same as file date)
- **Invalid:** `12-25` ✗ (wrong format)
- **Late but valid:** `09-30` ⚑ — 56 days old: valid record, but flag it
- **Rule:** ISO 8601 format (`YYYY-MM-DD`). Must not be after the file's business date. If more than 30 days old: flag it (not quarantine).

**What is ISO 8601?**
An international standard for date/time formats. `2026-11-25` = 25 November 2026. Used because it's unambiguous — `12/11/2026` could be December 11 or November 12 depending on country.

---

## Slide 17 - Lab 2: Your Mission (Design on Paper)

**Your mission:**

1. Copy the design template. **Read the file yourself** (`head`, `column` commands) before writing any rule.
2. Write one row per rule: area, field, check in plain English, category, route, and why.
3. Cover all six areas PLUS required fields AND the file header check.
4. Justify three routing decisions:
   - **Late ticket** — Why flag instead of quarantine?
   - **Duplicate** — Why skip instead of quarantine?
   - **Renamed header** — Why reject the whole file?
5. Answer: which date do your date rules compare against — today's date or the file's business date? **And why?**

**Stretch:** Ask your assistant to critique your table. Which of its additions would you reject, and why?

**Who:** Pairs — swap tables at minute 25.

---

## Slide 18 - Lab 2: Step-by-Step Playbook

**Step 1 — Copy the template:**
```bash
cp day3/design/validation-rules.template.md \
   day3/design/validation-rules-$L.md
```

**Step 2 — Read the data and reference lists:**
```bash
column -s, -t < day3/data/ticket_issue_AI_2026-11-25.csv | less -S
cat day3/data/ref/*.json
```
- `column -s, -t` — Formats the CSV as a readable table (separates columns by commas into aligned columns)
- `| less -S` — Shows the output one screen at a time, with horizontal scrolling
- `cat day3/data/ref/*.json` — Shows all reference data files (airline codes, fare classes, airports, currencies)

**Expected:** You can spot most defects by reading the data. Do NOT modify the file.

**Step 3 — Write rules:**
```
| R-15 | OD pair | od_pair | origin ≠ destination | business | quarantine | Same airport means no journey |
```
One row per rule. Category from the five layers.

**Step 4 — Three decisions:**
```
1. Late ticket: flag, because the money is valid and rules say settle it with a warning
2. Duplicate: skip and count, because it was already counted in this file
3. Renamed header: quarantine/schema the whole file, because every row would fail for the wrong reason
```

**Step 5 — The date question:**
Use the file's **business date** (from the file name: `2026-11-25`).

Why NOT today's date? If you rerun the pipeline next month, "today" is different — the same record would get a different result. The file's date never changes, so reruns always give the same answer.

**Step 6 — Commit and push:**
```bash
git add day3/design && git commit -m "m3 lab2: $L" && git push
```

---

## Slide 19 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- At least 18 rules, across all six areas plus required fields and the header check
- Every rule has a category (from the 5 layers) and a route (quarantine/flag/skip)
- Late ticket → `flag` (not quarantine). Duplicate → `skip` (not quarantine).
- A renamed header rejects the WHOLE file (not individual rows)
- Date rules use the file's business date (from the filename)

**Common mistakes:**

| Mistake | Why it's wrong | Fix |
|---------|---------------|-----|
| `airline_code ^[A-Z]{2}$` (regex letters only) | Rejects `6E` and `9W` — IATA codes can contain digits | Allow `[A-Z0-9]{2}` |
| Using `'today'` in a date rule | Rerun next month gives a different result | Use the date in the file name |
| One rule per defect you spotted | "R is wrong" is not a general rule | Write the general rule: "fare_class must be in the airline's published list" |
| Unsure of category | Pick from: wrong shape (format), unknown value (referential), wrong meaning (business) | |

---

## Slide 20 - Part 3 Intro: Rules as Data

**Part 3 covers:**
- How to express a validation rule as a JSON object
- Demo 2: classify with starter rules, add one, rerun, write zones
- Lab 3: add your rules until all 42 records route correctly

**Key idea:** Day 4's Lambda won't hard-code validation rules. It reads `validation_rules.json` — so rules can change via a pull request (reviewed before applied), without changing any code.

---

## Slide 21 - Concept 4: Rules as Data

**What is a "rule as data"?**
Instead of writing `if airline_code not in ['AI', 'BA', 'EK']: quarantine(...)` in Python, you write a JSON object that describes the check. A generic program reads the JSON and applies it. This way, changing a rule = editing a JSON file (with review), not editing Python code (with testing + deployment).

---

**Example rule 1 — Ticket prefix check:**
```json
{"id": "R-11",
 "type": "ticket_prefix",
 "field": "ticket_number",
 "airline_field": "airline_code",
 "reason": "referential",
 "on_fail": "quarantine",
 "why": "The prefix must belong to the issuer."}
```

| Field | Meaning |
|-------|---------|
| `id` | Unique rule ID — referenced in quarantine sidecar files |
| `type` | Which check to run — `ticket_prefix` means "check that the ticket number's prefix matches the airline" |
| `field` | Which CSV column to check |
| `airline_field` | Which column holds the airline code (needed to look up the correct prefix) |
| `reason` | The validation layer: `referential` — the prefix doesn't match what's in reference data |
| `on_fail` | Where to send it: `quarantine` → `quarantine/referential/` |
| `why` | Human-readable reason — mandatory, a reviewer reads this before approving a rule change |

---

**Example rule 2 — Late ticket:**
```json
{"id": "R-18",
 "type": "date_within_days",
 "field": "issue_date",
 "days": 30,
 "reason": "late",
 "on_fail": "flag",
 "why": "Late but valid: settle it, flag it."}
```

| Field | Meaning |
|-------|---------|
| `type` | `date_within_days` — checks if the date is within N days of the business date |
| `days` | 30 — if the ticket is more than 30 days old, it triggers |
| `reason` | `late` — not a hard failure, just a note |
| `on_fail` | `flag` → goes to `validated/` with a flag marker |

**The 12 rule types** are documented in `day3/rules/RULE_TYPES.md`. Examples:
- `regex` — matches a pattern
- `in_ref` — value must exist in a reference list
- `ticket_prefix` — ticket number's prefix matches the airline
- `od_distinct` — origin ≠ destination
- `date_within_days` — issue date within N days

**The three `on_fail` routes:**
- `quarantine` → written to `quarantine/<reason>/` with a sidecar
- `flag` → written to `validated/` with a flag field set to `true`
- `skip` → not written anywhere, but counted in the manifest

---

## Slide 22 - Demo 2: Classify With Starter Rules

**What the instructor shows:**

**Step 1 — Start from the template:**
```bash
cp day3/rules/validation_rules.template.json \
   day3/rules/validation_rules.json
```
The template has 4 record rules + 1 header rule (not enough to catch all 20 defects).

**Step 2 — Classify and check:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv --check
```
- `classify.py` — Reads the CSV, applies each rule in `validation_rules.json`, routes each record to `validated/`, `quarantine/<reason>/`, `flag`, or `skip`
- `--check` — Compares results against the answer key (the expected routing for all 42 records)

**Expected:** `27/42` — 15 records routed wrong. Each miss shows a line like:
```
line 23: expected quarantine/business  got validated - no rule caught it  (OD pair: od_pair)
```

**Step 3 — Read the miss:** `BOM-BOM` went to `validated/` because there was no rule catching `origin = destination`. Which layer catches it? Business.

**Step 4 — Add the rule, rerun:**
```json
{"id": "R-15", "type": "od_distinct", "field": "od_pair",
 "reason": "business", "on_fail": "quarantine", "why": "..."}
```
Rerun `--check`. **Expected:** `28/42` — one rule, one fix.

**Step 5 — Write zones with 5 rules:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv \
  --zones day3/outputs/zones --cid $L-d3-001
```
- `--zones` — Write the output files to the specified folder (locally, not S3)
- `--cid` — Attach this correlation ID to the manifest and output files

**Expected:** `33 + 1 + 8 = 42: BALANCED` — but only 28/42 correct (more rules needed).

**Step 6 — Switch to the completed rules:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv \
  --rules <solution> --check \
  --zones day3/outputs/zones-solution
```
**Expected:** `42/42`. `validated/` has 22 rows (21 clean + 1 flagged).

---

## Slide 23 - Lab 3: Your Mission (Rules to 42/42)

**Your mission:**

1. Copy the template to `day3/rules/validation_rules.json`
2. Translate your Lab 2 paper rule table into JSON rules (use `RULE_TYPES.md` for the 12 available types)
3. Run `--check`. Fix rules, not the file, until 42/42
4. Check the resend file — it must be rejected WHOLE as `quarantine/schema`
5. Write zones and confirm the manifest is balanced. Push.

**Stretch:** Ask your assistant to generate the rules JSON from your paper table. Run `--check`. What did it get wrong?

**Who:** Pairs — one writes JSON, one reads the `--check` output.

---

## Slide 24 - Lab 3: Step-by-Step Playbook

**Step 1 — Start from template:**
```bash
cp day3/rules/validation_rules.template.json \
   day3/rules/validation_rules.json
```

**Step 2 — Add your rules:**
```bash
code day3/rules/validation_rules.json day3/rules/RULE_TYPES.md
```
Open both files side by side. Each rule needs: `id`, `type`, `field(s)`, `reason`, `on_fail`, `why`.

**Step 3 — Check, read misses, loop:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv --check
```
Work toward 42/42. Count how many loops (add-rule → check → repeat) it takes.

**Step 4 — Check the resend file (renamed header):**
```bash
python3 day3/scripts/classify.py \
  day3/data/ticket_issue_AI_2026-11-25_resend.csv --check
```
**Expected:** `WHOLE FILE → quarantine/schema/` — `1/1` (1 file, correctly rejected whole)

**What is the resend file?**
`ticket_issue_AI_2026-11-25_resend.csv` — the same data but with a renamed column header. It represents the scenario where the agency re-sent the file with a column renamed.

**Step 5 — Write zones and read the manifest:**
```bash
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv \
  --zones day3/outputs/zones
cat day3/outputs/zones/manifests/*/*.manifest.json
```
**Expected manifest:** `balanced: true; 21 + 1 + 19 + 1; five version pins`

**Step 6 — Commit and push:**
```bash
git add day3/rules
git commit -m "m3 lab3: $L 42/42, <n> rules, <k> loops" && git push
```
**Note:** Zone output files (`day3/outputs/zones/`) are git-ignored — they don't get pushed. Only the rules JSON is versioned.

---

## Slide 25 - Lab 3: Checkpoint Before Part 4

**You're ready if:**
- `--check` says `42/42 records routed as expected`
- The resend file is rejected whole: `quarantine/schema`
- Every rule has a `why` field
- `validated/` has 22 rows; manifest says `42 = 21 + 1 + 19 + 1`
- Rules file is pushed; zone output files are NOT pushed (git-ignored)

**Common problems:**

| Error | Cause | Fix |
|-------|-------|-----|
| `line 3: expected quarantine/format got quarantine/referential` | No format rule for `airline_code`, so the referential (lookup) rule caught `'AIR'` first | Add a format rule that catches 3-character airline codes before the lookup |
| `line 20: expected flagged/late got quarantine/business` | Late rule's `on_fail` is set to `quarantine` | Change to `reason: "late"` and `on_fail: "flag"` |
| `unknown type 'range'` | `'range'` is not one of the 12 supported types | Use `min_exclusive` for "greater than 0" checks |

---

## Slide 26 - Part 4 Intro: Audit & the BRD

**Part 4 covers:**
- Lambda vs Glue — which compute service to use for this workload
- Reruns, lineage, the manifest — how to make the pipeline auditable
- The four "same data again" cases — duplicates, resends, reruns
- Demo 3 and Lab 4: Bedrock drafts the BRD, you review and finish it

---

## Slide 27 - Concept 5: Lambda or Glue?

**What is AWS Glue?**
AWS Glue is a managed ETL (Extract, Transform, Load) service that runs Apache Spark jobs. It's designed for processing large amounts of data — joining tables, transforming data at scale, running for hours if needed.

**Side-by-side comparison:**

| Property | Lambda | Glue (Spark job) |
|----------|--------|-----------------|
| **Cold start** | Seconds (see `Init Duration` from Day 1) | Longer — a job starts, not a function call |
| **Max run time** | 15 minutes | Hours, if needed |
| **Memory / disk** | Up to 10 GB memory / 10 GB `/tmp` | Workers (DPUs) you configure |
| **Billing** | Per millisecond of run time | Per DPU-second, with a **1-minute minimum** |
| **Best for** | Files of MBs, one file at a time | GBs of data, joins across many files |
| **Our workload** | ✅ Start here: ~40 files/night, ~20 MB total | Revisit if files grow to GBs |

**What is a DPU?**
Data Processing Unit — the billing unit for Glue. Each DPU is 4 vCPUs + 16 GB RAM. You choose how many DPUs to use. The 1-minute minimum means: even a 10-second job costs 60 seconds of DPU billing.

**Why Lambda wins for our workload:**
- ~40 files a night, ~20 MB each: easily fits in Lambda's limits
- Row-level checks (validate one record at a time) don't need Spark's distributed processing
- Glue's 1-minute minimum per job would be expensive at this scale

**When to switch to Glue (future):**
- Files grow to GBs
- Need to JOIN across multiple source tables
- Processing takes longer than 15 minutes

**Day 5 adds a third option:** Fargate (ECS containers) — for the gap between Lambda's limits and Glue's minimum cost.

---

## Slide 28 - Concept 6: Reruns, Lineage, the Manifest

**What is "lineage"?**
Data lineage = knowing where every piece of data came from. Like a chain of custody document: "this record came from this file, processed by this version of this code, using these reference lists."

**The manifest file** (written by the classifier to `day3/outputs/zones/manifests/`):

```json
{"source_key":    "raw/ticket_issue_AI_2026-11-25.csv",
 "source_sha256": "38dbf39b…",         // pin 1: which exact file
 "business_date": "2026-11-25",
 "rules_sha256":  "6e4aa848…",         // pin 2: which version of rules
 "ref_data_sha256": "8040b020…",       // pin 3: which reference lists
 "classifier_sha256": "…",             // pin 4: which version of the code
                                        // pin 5: correlation_id (from upload)
 "correlation_id": "priya-d3-001",
 "rows_in": 42,
 "validated": 21,   // clean rows; zone holds 22 (21 clean + 1 flagged)
 "flagged": 1,
 "quarantined": {"format": 9, "referential": 5,
                 "business": 3, "required": 2},
 "duplicates": 1,
 "balanced": true}
```

**What is SHA256?**
A "fingerprint" for a file — a fixed-length string (like `38dbf39b...`) that changes if even one byte of the file changes. Used here to pin exactly which version of the source file, rules, reference data, and code was used for this run.

**The five pins explained:**
- **Pin 1:** `source_sha256` — exactly which bytes of the input file
- **Pin 2:** `rules_sha256` — which version of `validation_rules.json`
- **Pin 3:** `ref_data_sha256` — which version of airline/airport/currency lists
- **Pin 4:** `classifier_sha256` — which version of the classifier code
- **Pin 5:** `correlation_id` — which pipeline run (links to CloudWatch logs)

**Why five pins?** If you have the same five values, you can re-run the pipeline a year later on a different machine and get the exact same results. That's what "auditable" means.

**The five rules of the manifest:**
1. Same source + date + rules + reference data + code → same routing every time
2. Dates come from the file name, never from "today's date"
3. Every output names its source: source key, line number, rule ID, correlation ID
4. The manifest must balance: `rows_in = validated + flagged + quarantined + duplicates`
5. If the sum doesn't balance, the pipeline isn't done — regardless of what the logs say

---

## Slide 29 - Concept 7: The Same Data Again (Four Repeat Cases)

**Four ways the "same data" can arrive — only one should produce a new validation result:**

| Case | What arrives | How to detect it | Correct outcome |
|------|-------------|-----------------|-----------------|
| **Duplicate delivery** | Same S3 event fired twice (no new upload) | `key + versionId` already processed | Skip; log it; don't process again |
| **Resend, same content** | New upload, same bytes (ETag matches) | `source_sha256` already processed | Skip; log it |
| **Duplicate ticket row** | Same `ticket_number` appears twice IN THE SAME file | Unique rule R-19 (within-file dedup) | Skip that row; note it in the manifest |
| **Rerun after a rule fix** | Deliberate re-run with a new `rules_sha256` | `rules_sha256` is different → new run | NEW result; old outputs kept for audit |

**Key design notes:**

**On production:** Use S3 Versioning + Object Lock. A re-upload adds a new version, the original stays. The idempotency key is `(S3 key, versionId)`.

**In our lab bucket:** No versioning configured — the resend overwrote `raw/`. (This is why the two ETags were the same in Lab 1.)

**Reruns are EXPLICIT:** A rule fix creates a NEW run with a new run ID and a new `rules_sha256`. Old outputs are kept for audit. You can compare the two results side by side.

**Write all four cases in the BRD** (Lab 4): each case must be a formal requirement with an acceptance criterion.

---

## Slide 30 - Demo 3: Bedrock Drafts the BRD

**What is a BRD?**
Business Requirements Document — a document that describes WHAT the system must do (requirements) and HOW you'll verify it's done correctly (acceptance criteria). Written before any code, so engineers and business stakeholders agree on requirements.

**What the instructor shows:**

**Step 1 — Open the BRD prompt:**
```bash
code day3/prompts/m3-brd-prompt.md
```
5-section prompt with a `## REVISION` section and 3 `<FILL>` markers:
- `<FILL: volume>` — how many files and records per day
- `<FILL: top 5 rules>` — the most important rules from your Lab 3 JSON
- `<FILL: non-goal>` — something the BRD must NOT include

**Step 2 — Draft 1:**
```bash
python3 day3/scripts/draft_brd.py --learner trainer --profile accelya-ai
```
**Expected:** 6 sections, about 1,800 tokens in the output. Saved as `...v1.md`.

**Step 3 — Review with BRD checklist:**
```bash
cp day3/reviews/m3-brd-review.template.md day3/reviews/m3-brd-review-trainer.md
```
**Expected (rehearsal score): 9/15.** Issues spotted: "Any order" for the validation layers (wrong — order matters!), no mention of reruns.

**Step 4 — Paste revision notes, draft 2:**
Add notes under `## REVISION` in the prompt, then:
```bash
python3 day3/scripts/draft_brd.py --learner trainer --profile accelya-ai --draft 2
```
**Expected (rehearsal score): 11/15.** 3 of the 5 notes were applied — 2 were missed.

**Step 5 — Finish by hand:**
Manually edit the draft to fix what the AI missed:
- `FR-6`: The boundary date is 30 days before the business date (e.g., `2026-10-26` for a file dated `2026-11-25`) — the AI wrote 29 days
- NFRs: Point at open questions rather than making assumptions

**Expected final score: 13/15 PASS.** Two hand edits, no third Bedrock call.

**The lesson:** AI drafts and revises. A human checks each revision note was applied and signs it off. Never assume all notes were applied — check every one.

---

## Slide 31 - Lab 4: Your Mission (Draft, Review, Revise, Finish the BRD)

**Your mission:**

1. AI sandbox. Fill the 3 `<FILL>` markers: volume, your top 5 rules from Lab 3, one non-goal.
2. Draft 1. Review and score it with the BRD checklist.
3. Write revision notes under `## REVISION`. Draft 2. Re-score.
4. Check that each note was applied. Finish by hand to a PASS (≥12/15, every dimension ≥2).
5. Commit prompt, drafts, and review. Push.

**Stretch:** Give draft 2 to a neighbour without your revision notes. Can they identify what you fixed by hand?

**Budget:** 2 Bedrock calls (1 for each draft).

---

## Slide 32 - Lab 4: Step-by-Step Playbook

**Step 1 — AI sandbox credentials:**
```bash
aws configure --profile accelya-ai   # + session token if shown
aws sts get-caller-identity --profile accelya-ai --query Account --output text
```
**Expected:** The AI sandbox account number.

**Step 2 — Fill the prompt:**
```bash
code day3/prompts/m3-brd-prompt.md
```
3 `<FILL>` markers. `## REVISION` empty for now. Your top 5 rules from Lab 3, one line each.

**Step 3 — Draft 1:**
```bash
python3 day3/scripts/draft_brd.py --learner $L --profile accelya-ai
```
**Expected:** `profile=accelya-ai`, same account. Saved as `...-v1.md`.

**Step 4 — Review it:**
```bash
cp day3/reviews/m3-brd-review.template.md \
   day3/reviews/m3-brd-review-$L.md
```
9 checklist items + 5 scored dimensions + write your revision notes.

**Step 5 — Draft 2, then finish by hand:**
Paste notes under `## REVISION`, then:
```bash
python3 day3/scripts/draft_brd.py --learner $L --profile accelya-ai --draft 2
```
Re-score. Check EVERY note was applied. Edit the markdown file by hand until it passes.

**Step 6 — Commit and push:**
```bash
git add day3/prompts day3/outputs day3/reviews
git commit -m "m3 lab4: $L BRD" && git push
```
**Expected:** Prompt, both drafts, and review are versioned together.

---

## Slide 33 - Lab 4: Checkpoint Before Wrap-Up

**You're ready if:**
- Draft 1 has a score with evidence and at least 3 revision notes
- Draft 2 was checked note-by-note (not just "it looks better")
- Finished BRD passes: ≥12/15, every dimension ≥2
- The four repeat cases AND the logging contract are listed as requirements
- Prompt, both drafts, and review are pushed

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| No working credentials | AI sandbox expired | Restart sandbox, re-run `aws configure --profile accelya-ai` |
| Bedrock error / no call | Quota exhausted | Use `day3/samples/m3-brd-sample-v1.md` and `-v2.md` |
| Draft 2 needs revision notes | `## REVISION` section is empty in the prompt | Add notes under `## REVISION`, then run `--draft 2` |
| Draft names specific AWS services | A non-goal was violated — BRD should be service-agnostic | That's a revision note: "do not name specific AWS services" |

---

## Slide 34 - Review: Anti-Patterns

**Five things that will be caught in review from tomorrow:**

---

**Anti-pattern 01 — Validating against today's date**

| What happened | What to do instead |
|---------------|--------------------|
| `date.today()` used in a date rule | Use the file's business date (from the filename). Reruns must give the same answer. |

---

**Anti-pattern 02 — Quarantining late tickets and duplicates**

| What happened | What to do instead |
|---------------|--------------------|
| Late tickets → `quarantine/late/`. Duplicate rows → `quarantine/duplicate/` | Late = `flag` (valid, settle it with a note). Duplicate = `skip` (count it, write it nowhere). |

---

**Anti-pattern 03 — Fixing the data**

| What happened | What to do instead |
|---------------|--------------------|
| Editing the CSV until `--check` passes | Fix the RULE. `raw/` is evidence and must never change. |

---

**Anti-pattern 04 — Trusting the revision**

| What happened | What to do instead |
|---------------|--------------------|
| Assuming draft 2 applied every revision note | Check each note one by one. Finish by hand. Re-score. |

---

**Anti-pattern 05 — Silent drops**

| What happened | What to do instead |
|---------------|--------------------|
| A record goes nowhere and is counted nowhere | A manifest that balances: `rows_in = rows_out`. Unbalanced = unfinished. |

---

## Slide 35 - Review: Before You Leave the Room

**Final checklist:**
- Lab 1: evidence + zone table pushed; Day 1 stack cleaned up
- Lab 2: paper rule design pushed
- Lab 3: rules at 42/42 pushed
- Lab 4: prompt, both drafts, and BRD review pushed
- End the AI sandbox

```bash
git status   # nothing unpushed
git push

python3 day3/scripts/classify.py \
  day3/data/ticket_issue_AI_2026-11-25.csv --check
# Expected: CHECK against expected routing: 42/42
```

**Note:** Lab 1's stack was deleted by the cleanup script. No other AWS resources remain.

---

## Slide 36 - Day 3 → Day 4

**Tomorrow: Build the validator Lambda from today's design**

Today's rules file, zones, and BRD become a real Lambda function with structured logging, unit tests, and a SAM template.

| What | What it means |
|------|---------------|
| **WE BUILD** | The validator Lambda — reads your `validation_rules.json`, writes records to `validated/` and `quarantine/<reason>/` in S3 |
| **WE LOG** | Powertools Logger — the logging contract from Day 2, now emitted by an AWS-provided library, still checked by Day 2's checker |
| **WE TEST** | Unit tests from today's 42 records + the resend file — happy path and all failure types |

**What is AWS Lambda Powertools?**
A Python library made by AWS specifically for Lambda functions. It makes it easy to write structured JSON logs, add tracing, capture metrics, and more — without writing all that boilerplate code yourself.

**Bring your day3 branch:** Day 4 starts from YOUR `validation_rules.json`.

---

## Slide 37 - Day 3: Wrapped

**Summary of what you accomplished today:**

**You Landed:**
- A file in `raw/`, missed the filter with a root upload, and learned the difference between a duplicate delivery and a resend

**You Decided:**
- Where every record goes and why: 19+ rules, 42 records, a balanced manifest
- Routes: 21 clean to `validated/`, 1 flagged to `validated/`, 19 quarantined across 4 reason folders, 1 duplicate skipped

**You Signed Off:**
- A BRD that Bedrock drafted, you reviewed and scored, and a human finished — covering functional requirements, non-functional requirements, the four repeat cases, and the logging contract

**Core principle of Day 3:**
_"Design first. Prove it on data."_
- Design the zones and rules on paper
- Express rules as data (JSON)
- Prove against an answer key (42/42)
- Document as requirements (BRD)
- Then build the code (Day 4)

**Next:** Day 4 — Agentic Batch Processing Implementation · Thu 09:30

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Zone** | An S3 folder with strict rules about what data it holds and what that guarantees |
| **Zone model** | The design of `raw/` → `validated/` or `quarantine/<reason>/` → `curated/` |
| **raw/** | Untouched original file — evidence. Never modified. Rerun from here if something goes wrong. |
| **validated/** | Records that passed all rules (clean + flagged). Ready for settlement. |
| **quarantine/** | Records that failed validation, split by reason. Each has a sidecar explaining why. |
| **curated/** | Reporting-ready data, built only from `validated/` (Day 5) |
| **sidecar** | A companion file written alongside a quarantined record — says which rule failed and which line |
| **manifest** | A JSON file recording everything about a pipeline run: source, rules used, row counts, balanced flag |
| **balanced manifest** | `rows_in = validated + flagged + quarantined + duplicates` — if not balanced, pipeline isn't done |
| **ETag** | A fingerprint of an S3 file's content — changes if the bytes change, same if bytes are the same |
| **At-least-once delivery** | S3 guarantees the event will be delivered — but sometimes delivers it twice |
| **Duplicate delivery** | Same S3 event fired twice — no new upload. Same key, same event ID. |
| **Resend** | A new upload of the same file. New S3 event, new ETag (or same if content unchanged). |
| **Idempotency key** | A unique identifier (key + versionId, or SHA256) used to detect "already processed this" |
| **S3 Versioning** | S3 feature that keeps all versions of an object — a re-upload doesn't overwrite, it adds a version |
| **Object Lock** | S3 feature that prevents an object from being deleted or overwritten for a set period |
| **Classifier** | The `classify.py` script — reads the CSV, applies rules, routes records to zones |
| **Answer key** | The expected routing for all 42 records — `--check` compares your rules' output to this |
| **Loop count** | How many add-rule → check → repeat cycles needed to reach 42/42 |
| **validation_rules.json** | JSON file listing all validation rules — read by the classifier and Day 4's Lambda |
| **RULE_TYPES.md** | Documentation of the 12 available rule types (`regex`, `in_ref`, `ticket_prefix`, etc.) |
| **SHA256** | A 64-character fingerprint of a file — changes if even one byte changes |
| **Five pins** | The five SHA256 values in the manifest that together guarantee a rerun gives the same result |
| **BRD** | Business Requirements Document — describes WHAT the system must do, before any code |
| **NFR** | Non-Functional Requirement — how the system must behave (performance, security, auditability) |
| **AWS Glue** | Managed Spark ETL service — for GB-scale data, joins, and long-running jobs |
| **DPU** | Data Processing Unit — billing unit for Glue (4 vCPUs + 16 GB RAM) |
| **ETL** | Extract, Transform, Load — reading data, processing it, writing it somewhere else |
| **Fargate** | AWS container running service — between Lambda (small) and Glue (big) |
| **Powertools Logger** | AWS-provided Python library for writing structured logs from Lambda |
| **business date** | The date the data belongs to (from the filename), not today's date |
| **lineage** | Knowing exactly where every piece of data came from and what processed it |
| **Rerun** | Re-running the pipeline with new rules — explicitly triggered, produces a new run ID |
| **OD pair** | Origin-Destination pair — departure and arrival airport codes (e.g., `BOM-DXB`) |
| **IATA code** | 2-character airline identifier from the International Air Transport Association (`AI`, `6E`, `EK`) |
| **fare break** | The base fare amount for a ticket segment |
| **PNR** | Passenger Name Record — 6-character booking reference (`XKPQ12`) |
| **ticket prefix** | The 3-digit airline number at the start of a ticket number (`098` = Air India) |
| **referential check** | Verifying a value exists in a reference list (airline codes, airports, currencies) |
| **business check** | Verifying a value is semantically meaningful (origin ≠ destination) |
| **flag** | Mark a record as `validated/` but with a warning note — settles but is noted |
| **skip** | Don't write a record anywhere — just count it in the manifest (used for in-file duplicates) |
| **settlement** | The airline industry process of calculating and paying money between parties |
| **ISO 8601** | International date format standard: `YYYY-MM-DD` (e.g., `2026-11-25`) |
| **Athena** | AWS query service for running SQL queries on files stored in S3 |
