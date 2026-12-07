# DAY 8 - Module 8: Agentic Development Using AWS
### Topic: Ask the Model. Never Wait on It.
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Wed 2 Dec, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 8 is about:**

Yesterday (Day 7), every cancellation event got exactly one decision — APPROVE, REJECT, or MANUAL_REVIEW — stored once, safely replayable. Today, before an APPROVE decision is finalized, the system asks an **AI model** a question: *"Is this refund risky?"*

If the model says the refund looks risky, the system doesn't automatically approve it. Instead, it holds the decision back for a human reviewer.

**Key phrase on the slide:** *"Ask the model. Never wait on it."*

This means:
- The system will ask the model for a risk score
- But it will NOT wait forever for an answer — there is a strict time limit
- If the model is slow, down, or unreachable, the system falls back safely to MANUAL_REVIEW rather than blindly approving

**What is being added today:**
- **Step 5e** (the decision step in the decider) gets a risk score from **SageMaker Serverless Inference**
- A strict **time budget** — how long the system is willing to wait for the model
- A **pinned model version** — exactly which version of the model was used is recorded in every decision
- A **fallback** — if the model can't answer, the decision goes to a human, never approved blindly
- A **metric** — a measurement emitted automatically through a special log line format (EMF)

**Where does Day 8 fit?**
- Day 7: Events get decided by rules — no AI model involved.
- Day 8: An AI model scores APPROVE decisions for risk before they go through.
- Day 9: Add dashboards, alarms, tighter security (IAM), and cost tracking for everything built so far.

---

## Slide 2 - Day 7 → Day 8 Transition

**What changes today:**

Day 7 was all about making a decision once and safely handling duplicates. Day 8 inserts an AI model into the middle of that decision pipeline — but only for APPROVE decisions.

**Day 7 recap:** One decision per event, stored safely, replayable, idempotent.

**Day 8 new behavior:** An APPROVE decision goes through one extra check — a model scores it for risk. If the model says it's risky, the decision changes from APPROVE to MANUAL_REVIEW (holds it for a human).

**Important rule:** The model can **hold** a refund (send it to a human reviewer). It can NEVER **refuse** one (that still requires a human to decide).

**What the starter gives you:** Day 7's complete decider code is provided already working. You build the new model-call logic on top of it.

---

## Slide 3 - What's New Today

**Three new things a model call needs before it touches a refund:**

### 1. An Endpoint — SageMaker Serverless

**What is SageMaker?**
Amazon SageMaker is AWS's machine learning platform. It's a service where you can train and host AI models. Think of it as a restaurant kitchen where you cook (train) the food (model) and serve it to customers (make predictions).

**What is a "model artefact"?**
A model artefact is the packaged, ready-to-use version of a trained AI model — like a .zip file containing everything needed to run predictions: the model parameters and the code to load them. Think of it as a recipe card that a chef (the server) uses to make a dish.

**What is an "endpoint"?**
An endpoint is a web address where your model is hosted and ready to receive prediction requests. Think of it as a counter where you walk up, show the model your data, and it gives you an answer.

**What is SageMaker Serverless Inference?**
A special type of endpoint that AWS only runs when requests come in. When no requests are coming, it "turns off" (scales to zero) and you pay nothing. When requests arrive, it starts up — which takes a few seconds (the "cold start"). It scales back down automatically when idle.

**What is a "pinned version"?**
A pinned version means: every decision record names exactly which model version answered the question. If the model is updated to v2, v1 answers are still valid — you just know which version answered each time. Think of it as the doctor noting which drug they prescribed, so if there's a problem later, you know which one.

### 2. A Budget — Time, Then a Fallback

**What is a "time budget"?**
A time budget is a strict limit on how long the system is willing to wait for the model's answer. Like a doctor who says "I'll wait 2 minutes for the lab results; if they don't arrive, I'll make a treatment decision without them."

**The budget rules on this slide:**
- Connect to the model endpoint: **1 second** maximum
- Read the model's answer: **2 seconds** maximum
- Total per call: **3 seconds** maximum, no retries
- If the model doesn't answer in time: decision → MANUAL_REVIEW with reason `R-NOMODEL`

### 3. A Metric — From the Log Line Itself (EMF)

**What is a metric?**
A metric is a number that measures something — like "how many manual_reviews did we get today?" or "how many model calls timed out?"

**What is EMF (Embedded Metric Format)?**
Normally, to create a metric, your code calls a separate AWS API (`PutMetricData`). EMF lets you skip that API call entirely — you just write a special formatted log line, and CloudWatch automatically reads it and creates the metric. The log line does double duty: it's both a log record AND a metric.

**What is the `recommendation_count` metric?**
This metric counts how many times each type of recommendation was made (auto_approve, manual_review, reject_suggested, no_model). The Lab counts these directly from the log lines, without any extra code.

---

## Slide 4 - By 13:30 You Will Be Able To

**Six things you will accomplish today:**

| # | Task | Plain English meaning |
|---|------|----------------------|
| 01 | Choose where the model runs | Decide whether the model runs inside the Lambda or behind a SageMaker endpoint, on evidence |
| 02 | Ship a model artefact | Package and publish the model to S3, deploy it as a SageMaker endpoint |
| 03 | Turn scores into decisions | Write `risk.py` — convert the model's 0-to-1 score into a decision recommendation |
| 04 | Put the model in step 5e | Wire everything together in `handler.py`: call the model for APPROVE decisions, fall back safely if it fails |
| 05 | Metrics without an API call | Use EMF to emit metrics from log lines — no `PutMetricData` call needed |
| 06 | Survive a missing model | Deploy with a 1-millisecond timeout to prove the fallback works: all failures become R-NOMODEL, nothing approved blind |

---

## Slide 5 - Agenda: 4 Hours

**Schedule for the day:**

| Time | Activity | What's covered |
|------|----------|---------------|
| 09:30 | Sync and deploy | Get Day 8 code, deploy stack (~5 min) |
| 09:45 | Part 1: Where the model runs | Lambda vs SageMaker, time budget, Demo 1, Lab 1 |
| 10:25 | Part 2: The model as an artefact | Package model.tar.gz, endpoint, Lab 2 |
| 11:00 | Break | 15 minutes |
| 11:15 | Part 3: Features and bands | `risk.py` — score → recommendation → decision, Lab 3 |
| 11:50 | Part 4: The model in the decision | Step 5e end-to-end, EMF, Demo 2, Lab 4 |
| 12:50 | Part 5: The fallback | All ways the model fails, Demo 3, Lab 5, review, cleanup |

---

## Slide 6 - Lab 0: Step-by-Step Playbook (Sync and Deploy)

**This is the setup lab** — get the code ready and deploy the Day 8 stack to AWS.

---

### Step 1: Activate venv and push Day 7 work

```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
git add day7; git commit -m "m7: $L"; git push
```

**What this does:**
- `source .venv/bin/activate` — Switches into your Python virtual environment (a controlled workspace where all tools are available)
- `source day1/scripts/env.sh <id>` — Loads your personal settings: learner ID, resource names, AWS region
- `git add day7` — Prepares your Day 7 files for saving
- `git commit -m "m7: $L"` — Saves your Day 7 work with a label
- `git push` — Uploads your saved work to the shared Git server

**Expected:** All three steps run without errors, even if nothing changed.

---

### Step 2: Pull latest code and create Day 8 branch

```bash
git checkout main && git pull
git checkout -b day8-$L
pip install -q -r requirements.txt
```

**What this does:**
- `git checkout main && git pull` — Gets the latest shared code (including Day 8 starter files)
- `git checkout -b day8-$L` — Creates a personal copy of the codebase just for you to work on today
- `pip install -q -r requirements.txt` — Downloads all Python libraries your code needs

**Expected:** You now have the `day8/` starter folder. It contains Day 7's decider code already working, plus new Day 8 files including logging contract v1.3.

---

### Step 3: Run the scoreboard (tests)

```bash
python3 day8/tests/run_tests.py
```

**Expected output:** `decide 24/24 (given), risk 0/23, decider 9/35 -> keep going`

**What these numbers mean:**
- `decide 24/24` — Day 7's decision logic: all 24 tests passing (given to you already working)
- `risk 0/23` — Today's new `risk.py` module: 0 of 23 tests passing (you'll write this in Lab 3)
- `decider 9/35` — The updated handler with model integration: 9 of 35 tests passing (you'll complete in Lab 4)

---

### Step 4: Verify AWS identity

```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text
```

**Expected:** Your AWS account number from Pluralsight.

---

### Step 5: Deploy the stack (about 5 minutes)

```bash
source day8/scripts/env.sh <id>
cd day8 && python3 scripts/render_template.py && sam build … && sam deploy \
  --stack-name $S $F --parameter-overrides LearnerId=$L \
  CodeVersion=$(git rev-parse --short HEAD)
```

**What gets deployed (from `template.yaml`):**
- **Lambda function** (`accelya-m8-<id>-refund-decider`) — your Python code
- **DynamoDB tables** — same as Day 7: `IDEM` (idempotency) and `TICKETS` (ticket state)
- **SQS queues** — main queue and DLQ
- **SNS topics** — reviewer inbox and ops alerts
- **Kinesis Firehose streams** — for archiving events and decisions to S3
- **API Gateway** — HTTP endpoint for cancellation events
- **CloudWatch Alarms** — same monitoring as Day 7
- **S3 bucket** (`B`) — for archives AND for the model artefact
- **IAM Roles** — Lambda gets permission for DynamoDB, SQS, SNS, Firehose, and now also `sagemaker:InvokeEndpoint` to call the model

**No SageMaker endpoint yet:** Notice `ModelVersion=none` in the parameters — the model isn't deployed yet. You'll do that in Lab 2 after publishing the artefact.

**Expected:** `stack accelya-m8-<id> created (about 4.5 min)`

---

### Step 6: Print resource names

```bash
source day8/scripts/env.sh <id>
```

**Expected:** Prints all resource names:
- `API`, `Q`, `INBOX`, `B`, `FN` — same as Day 7
- `EP=none` — no SageMaker endpoint yet (because ModelVersion=none)
- `MV=none` — no model version deployed yet

---

## Slide 7 - Part 1 Intro: Where the Model Runs

**Part 1 covers:**
- Two places the model can run (inside Lambda vs behind a SageMaker endpoint)
- What serverless inference means
- How much time the system is willing to wait for a model answer
- Demo 1 and Lab 1

**The question:** The model that scores refund risk needs to run somewhere. Two options:
- **Option A:** The model runs inside the same Lambda function (like a recipe built into the chef's mind)
- **Option B:** The model runs behind a separate SageMaker endpoint (like a separate expert you call on the phone)

---

## Slide 8 - Concept 1: Lambda-Hosted Logic vs SageMaker

**The real story on this slide:**
The current model (`refund-risk-v1`) is just 4 numbers (coefficients) in a JSON file — very small and simple. Today it could fit inside the Lambda function. But the next version (v2) will be a larger model using a 300MB library called XGBoost. A team that retrained the model weekly wouldn't want to redeploy the entire Lambda each time — they just want to publish a new model file.

---

### Option A — Model Inside the Lambda (Lambda-Hosted)

**What it means:** Your model's code and data are packaged directly inside the Lambda function — like the chef memorized the recipe. Every time the Lambda runs, the model is already there in memory.

**Advantages:**
- **Very fast:** No network call needed. The model is already in memory — microseconds to run.
- **No cold start:** The Lambda may have a cold start (first time it's created), but once running, the model is always ready.
- **Simple:** No extra AWS service to manage.

**Disadvantages:**
- **Size limits:** Lambda ZIP files can't exceed 250MB unzipped; container images go up to 10GB (enough for most models but tight for huge ones)
- **Every model update = full Lambda deployment:** To update the model, you redeploy the whole Lambda function — including all its code and logic. More risk, slower release.

---

### Option B — SageMaker Serverless Endpoint

**What it means:** The model runs in a separate, dedicated service (like calling a specialist consultant on the phone). Your Lambda sends a request, waits for the answer, then continues.

**Advantages:**
- **Decoupled releases:** The model team can publish a new model version anytime — they just upload a new file. The Lambda doesn't change; it just points at the new version.
- **Handles large models:** SageMaker can run models up to 6GB in memory — much larger than Lambda's limits.
- **Scales to zero:** When not being called, the endpoint shuts down and costs $0.

**Disadvantages:**
- **Cold start:** If the endpoint has been idle, the first call takes 5–8 seconds to start up — this is the "cold start" you'll measure in Lab 2
- **Network latency:** Even when warm, the call takes about 40ms (compared to microseconds for Option A)
- **New failure mode:** The model call can fail (network issue, timeout, model error) — the decider must handle this gracefully

---

### Side-by-Side Comparison (all six criteria explained)

| Criterion | Option A: Inside Lambda | Option B: SageMaker Serverless |
|-----------|------------------------|-------------------------------|
| **Latency** (how fast) | Microseconds — the model is already in Lambda's memory, no network hop | ~40ms warm (small but real); 5–8s cold start after idle |
| **Size / Libraries** | Lambda ZIP: max 250MB unzipped; container image: max 10GB | Up to 6GB memory, any container image — no size problem |
| **New model version** | Requires redeploying the entire Lambda function | Just publish a new model file to S3 and update one config pin — Lambda unchanged |
| **Concurrency** (how many at once) | One copy of model per Lambda instance | `MaxConcurrency` setting controls how many parallel calls — beyond that, requests get throttled |
| **Cost** | Included in Lambda's per-millisecond charge | Pay per millisecond of inference + per GB processed; when idle: $0 |
| **What if model is slow or missing?** | Can't happen separately — if Lambda runs, model runs | Can happen — endpoint might be cold, throttled, or down. The decider must handle it (the fallback) |

---

### Key Facts on this Slide

**Fact 01 — Option A wins on latency:**
No network call means no delay. If the model changes rarely and speed is critical, inside-Lambda is simpler.

**Fact 02 — Option B wins on releases:**
The model team ships a new model file and updates one configuration pin (the `ModelVersion` parameter). The Lambda code doesn't change at all. This is why the course chooses Option B — it models a real-world team structure where the ML team owns the model separately.

**Fact 03 — Option B adds a failure mode:**
When you add a network call, you add the possibility that the call is slow or fails. Part 5 of today is entirely about handling this.

**Fact 04 — The course outline picks Option B:**
Module 8 uses SageMaker Serverless Inference — this matches the real-world pattern where AI models are hosted separately and invoked by other services.

**Fact 05 — You score it in Lab 1:**
Lab 1 gives you 6 criteria to score both options with facts (not opinions), including the cold-start timing you measure in Lab 2.

---

## Slide 9 - Concept 2: Serverless Inference

**What SageMaker Serverless actually does:**

You tell AWS two things: how much **memory** the model needs and how many **concurrent calls** it can handle at once. AWS then:
1. Spins up a container (like a tiny computer) running your model when a request arrives
2. Serves the request
3. Removes the container when requests stop coming in

When idle: no container exists, no charge. The next request after idle = cold start.

---

### Key Settings Explained

**`ServerlessConfig` — what it is and what each field does:**

This is the configuration you write in `template.yaml` to define your serverless endpoint. Think of it as the "spec sheet" for the tiny computer AWS will spin up.

| Field | Value | What it means in plain English |
|-------|-------|-------------------------------|
| `MemorySizeInMB` | 2048 MB | How much RAM the container gets. CPU scales proportionally with memory. |
| `MaxConcurrency` | 5 | How many simultaneous calls the endpoint can handle. The 6th call gets `ThrottlingException` — it has to wait or fail. This is set to match the SQS ESM's concurrency. |
| `ModelSetupTime` | 5–8 seconds | How long the container takes to start and load the model file on first call (cold start). |
| `Provisioned Concurrency` | Not used today | An optional setting that keeps N containers always warm (always running) to avoid cold starts entirely — costs money per hour even when idle. |

**What is ESM (Event Source Mapping)?**
ESM is the connection between SQS and Lambda. It controls how many messages Lambda processes at once. `MaxConcurrency` on the Lambda side should match `MaxConcurrency` on the SageMaker endpoint — otherwise, Lambda might call the endpoint 10 times simultaneously but the endpoint only handles 5, causing throttling on the other 5.

**What is `ThrottlingException`?**
An AWS error that means "you're sending too many requests too fast." The endpoint's `MaxConcurrency = 5` means if Lambda calls it 6 times at once, the 6th call gets this error. It's like 6 people trying to use a single toilet — 5 go in, the 6th is told to wait.

**Cold start timeline:**
1. Endpoint has been idle for an hour → container is gone
2. First request arrives → AWS starts a new container, loads `model.tar.gz`, runs `inference.py`
3. This takes 5–8 seconds
4. Subsequent calls (while container is running) take ~40ms — very fast

**Why one endpoint in the sandbox?**
The Pluralsight sandbox (the shared AWS account) allows only ONE SageMaker endpoint per learner. That's why the cleanup script at end of day must delete it — otherwise tomorrow you can't create a new one.

---

## Slide 10 - Concept 3: The Time Budget

**Why a time budget matters:**

Imagine a queue of 5 cancellation events. The Lambda has a maximum run time of **30 seconds**. SQS gives Lambda **180 seconds** (6 × 30s) to finish a batch before it assumes Lambda died and hands the batch to a different Lambda instance — causing duplicates.

If the model takes too long to answer, the Lambda might use all its time waiting — running past the safe deadline and creating a mess.

**The timing budget breakdown:**

| Time limit | Value | What it means |
|------------|-------|---------------|
| `visibility timeout` | 180 seconds | How long SQS waits before re-delivering the batch to another Lambda |
| `function timeout` | 30 seconds | Lambda's maximum execution time (increased from Day 7's 5s) |
| `nominal inference budget` | 15 seconds | Total time budget for model calls in this batch (5 records × 3s each) |
| `per-call budget` | 1s connect + 2s read | Each single model call must finish within 3 seconds total |
| `warm call` | ~40ms | Typical model response time when endpoint is already running |

**What is `visibility timeout`?**
When SQS delivers a message to Lambda, it "hides" it for the visibility timeout period. If Lambda doesn't acknowledge completing it within 180 seconds, SQS makes it visible again and hands it to another Lambda. The batch would be processed twice — duplicates.

**The 3 time paths the handler follows:**

**Path 1 — Enough time left (≥ 8 seconds remaining in the 30s window):**
The Lambda calls the model. If it responds in 3 seconds, the score is used. If not, it falls back to R-NOMODEL within the same 3-second window.

**Path 2 — Not enough time for a model call, but enough to commit (5–8 seconds remaining):**
The Lambda skips the model call entirely. It decides `R-NOMODEL` and commits the decision immediately within the remaining 5 seconds. No wasted time waiting for a model it can't afford to wait for.

**Path 3 — Almost no time left (< 5 seconds remaining):**
The Lambda returns the event record to SQS unchanged (`out_of_time`). SQS will redeliver it to the next Lambda instance — which will have the full 30 seconds again. The FIFO order is preserved because nothing was partially decided.

**Why one call per record and no retries?**
Three retry attempts at 3 seconds each = 9 seconds per record × 5 records = 45 seconds — way over the budget. So: one call, one timeout, move on.

**Why a committed replay costs nothing:**
If the event was already decided and committed (step 5f), replaying it doesn't call the model again. The idempotency check in step 5b finds the stored decision and skips to emit — zero model calls needed for replays.

---

## Slide 11 - Demo 1: Cold and Warm Model Calls

**The instructor shows live:**

**Step 1 — Check endpoint status:**
```bash
source day8/scripts/env.sh trainer
python3 day8/scripts/invoke_model.py
```
- Uses the trainer's AWS credentials to hit the pre-deployed endpoint
- `invoke_model.py` — a script that calls the SageMaker endpoint and prints the response

**Expected:** First call takes 5–8 seconds (cold start) OR gets `ModelNotReadyException` if still provisioning. Calls 2 and 3 take ~220ms (warm).

**Step 2 — What the model received:**
```json
{"features": {"amount_ratio": 0.9, "log_hours": 1.9459,
              "family_business": 1, "family_saver": 0}}
```
- These are the four input numbers the model uses to make its prediction
- `amount_ratio`: how big the refund is compared to the high-value threshold
- `log_hours`: how far in advance the cancellation is before departure
- `family_business` / `family_saver`: 1 or 0 — which fare class family the ticket belongs to

**Step 3 — Try to send a leak (extra data):**
```bash
python3 day8/scripts/invoke_model.py --leak
```
- `--leak` sends the features PLUS extra fields like passenger name
- Expected: `ModelError` — the endpoint refuses any input that isn't exactly the 4 features

**Step 4 — Measure the cold start in CloudWatch:**
The instructor shows the `ModelSetupTime` metric in CloudWatch under `AWS/SageMaker` — proving the cold start took several seconds. This is why the decider can't wait indefinitely.

---

## Slide 12 - Lab 1: Where Should the Model Run?

**Your mission:**

1. Use the AI assistant to generate both options (A = inside Lambda, B = SageMaker Serverless) with facts and sources — no recommendation
2. Score both options on 6 criteria in `day8/design/m8-lab1.template.md`, each with a justifying fact
3. Fill in the time budget table: batch size, per-call timeouts, worst-case total, function timeout, visibility timeout
4. Choose, name the deciding fact, commit and push (first push of `day8-<you>`)

**Stretch:** If v2 needs XGBoost (300MB library), how could Option A still work (using a container image), and what still favours Option B?

**Time:** 20 min | **Who:** Pairs, no AWS needed | **You ship:** `day8/design/m8-lab1-<you>.md`

---

## Slide 13 - Part 2 Intro: The Model as an Artefact

**What is an "artefact"?**
An artefact is the packaged, ready-to-use output of your build process. For a model: `model.tar.gz` — a compressed file containing everything needed to run the model (its parameters and inference code). Like a .zip file you can move around.

**Why "pinned version" matters:**
Just like pinning a specific code commit with `CodeVersion`, pinning a model version means every decision record says exactly WHICH model version was used. If the model gets updated to v2 tomorrow, you can still trace back and see that this specific refund was scored by v1.

**Part 2 covers:**
- How to package and publish a model file (`model.tar.gz`)
- The model card — documentation of what the model does and its limits
- Lab 2: publish, deploy, call it

---

## Slide 14 - Concept 4: The Artefact and the Pin

**What `publish_model.py` does:**

It packages the model files (`model.json` coefficients + `inference.py` serving code) into `model.tar.gz`, computes a `sha256` hash of the result, and uploads it to:
```
s3://<bucket>/models/refund-risk/refund-risk-v1/model.tar.gz
```

**The immutability rule:**
If you run `publish_model.py` again with the same files → it produces the same `model.tar.gz` with the same hash → it's a "no-op" (does nothing, says "already published"). If you change even one number in `model.json` and try to publish again → it REFUSES (because the bytes are different but the version name is the same). This prevents accidentally overwriting a model version with different content.

**This is the same rule as Day 5's ECR rule:** Docker container images also refuse to overwrite the same version tag with different content — immutable versioning is a safety pattern.

---

### The `template.yaml` Configuration Explained

```yaml
Parameters:
  ModelVersion: {Default: none}

Conditions:
  HasModel: !Not [!Equals [!Ref ModelVersion, none]]

RiskModel:
  Image: 683313688378.dkr.ecr.…/sagemaker-scikit-learn:1.2-1-cpu-py3
  ModelDataUrl: s3://<bucket>/models/refund-risk/${ModelVersion}/model.tar.gz
  Environment: {SAGEMAKER_PROGRAM: inference.py}

RiskEndpointConfig:
  ServerlessConfig: 2048 MB, MaxConcurrency 5

RiskEndpoint:
  accelya-m8-<id>-refund-risk

RefundDecider:
  MODEL_VERSION: !Ref ModelVersion
```

**Line-by-line explanation:**

- `ModelVersion: {Default: none}` — The model version parameter defaults to `none`, meaning no endpoint is created until you explicitly pass a version name
- `HasModel` — A CloudFormation condition: TRUE only if `ModelVersion` is not `none`
- `RiskModel` — A CloudFormation resource that tells SageMaker: "here's the model to host." Only created when `HasModel` is true.
- `Image: 683313688378.dkr.ecr.…` — The Docker container image that runs the model. Uses `scikit-learn` version `1.2` (a Python machine learning library). This is AWS's official image — like a pre-installed Python environment.
- `ModelDataUrl: s3://…/model.tar.gz` — Points to the model file in your S3 bucket. `${ModelVersion}` means it looks for `model.tar.gz` inside the folder named by the version string (e.g., `refund-risk-v1/`).
- `Environment: {SAGEMAKER_PROGRAM: inference.py}` — Tells the container which Python file handles incoming prediction requests.
- `RiskEndpointConfig` — Defines the compute settings: 2048MB RAM and max 5 simultaneous calls.
- `RiskEndpoint` — The actual web address: `accelya-m8-<id>-refund-risk`. This is what Lambda calls.
- `MODEL_VERSION: !Ref ModelVersion` — Passed to the Lambda as an environment variable. The Lambda uses this to verify the endpoint's response is from the expected model version — the "pin check."

---

**Key rules explained:**

**Rule 01 — Immutable versions:**
Same files = same bytes = already published. Different files = different bytes = REFUSE to publish under the same version name. This prevents accidentally overwriting a model that decisions already reference.

**Rule 02 — Write the pin every time:**
`sam deploy` remembers the last value of each parameter. If you don't pass `ModelVersion`, it keeps whatever was set before. Always pass it explicitly so the deployed configuration is readable and intentional.

**Rule 03 — Answer ≠ pin → no model:**
If the endpoint responds saying it is `refund-risk-v2` but the Lambda is pinned to `refund-risk-v1`, the decider treats this as a failure → `R-NOMODEL` with error `version_mismatch`. This prevents silently using the wrong model.

**Rule 04 — Two separate IAM roles:**
SageMaker gets a role that can only READ model files from `models/*` in S3. The Lambda gets a separate role that can only `InvokeEndpoint` on the one specific endpoint by name. Each service gets only the permissions it needs.

**Rule 05 — Upgrading to a new model is H5:**
Changing `ModelVersion` requires a formal review (H5 — Human review step 5 in the outline): compare v1 and v2 predictions on historical data, check for differences, then move the pin. Not done automatically today.

---

## Slide 15 - Concept 5: The Model Card

**What is a "model card"?**
A model card is a document that describes an AI model: what it does, what data it uses, how it was trained, what it can't do, and where it fails. Like a nutrition label on food — it tells you what's inside and any warnings.

**The model card for `refund-risk-v1`:**

**Question the model answers:** "How likely is a refund that the rules would approve to be disputed later?"

**Key finding:** Large refunds cancelled close to departure date score highest (most risky).

---

### The Four Features (Inputs)

The model uses exactly 4 numbers as input. Nothing else — no passenger names, no amounts, no PNRs. Only numbers derived from the event data.

| Feature | Type | Range | What it means |
|---------|------|-------|---------------|
| `amount_ratio` | Decimal | 0 to <1 | The refund amount divided by the currency's high-value threshold (INR 50000 or USD 600). If refund is near threshold, this approaches 1. |
| `log_hours` | Decimal | 0 to 6.6 | How many hours before departure the cancellation was made, transformed using natural logarithm. `ln(1 + hours)`. If cancelled AFTER departure day started: 0. |
| `family_business` | 0 or 1 | Binary | 1 if the fare class is "Business" family, 0 otherwise |
| `family_saver` | 0 or 1 | Binary | 1 if the fare class is "Saver" family, 0 otherwise |

**What is `log_hours` and why is it `ln(1 + hours)`?**
`ln` = natural logarithm. If hours = 0, `ln(1+0) = 0`. If hours = 720 (30 days), `ln(721) ≈ 6.6`. Using log compresses large differences into a manageable range — the difference between cancelling 1 hour vs 10 hours before departure matters more than 100 hours vs 110 hours.

**Why no PII in features?**
The features are all derived numbers — no passenger names, no PNRs, no amounts. The model never sees personal data. The endpoint also REFUSES any request that includes extra fields — it's like a strict form that rejects any unexpected entries.

**The formula:**
```
score = 1 / (1 + e^(-z))
z = -0.770 + 3.376·(amount_ratio) - 0.907·(log_hours) + 0.559·(family_business) - 0.430·(family_saver)
```

This is **logistic regression** — a statistical model that outputs a probability between 0 and 1. The coefficients (numbers like 3.376) are the model's learned weights. The model was trained on synthetic data — 20,000 fake cancellation records, seeded with a fixed random seed for reproducibility. Test AUC = 0.844 (decent accuracy for a teaching model).

**Why JSON, not pickle?**
A "pickle" file is a Python-specific serialization format. It requires the same version of Python and the same libraries to open. JSON is universal — it doesn't matter what version of Python is running. Using JSON for the model file avoids version mismatch issues between training and serving.

**Bands are in `ref/policy.json` not in the model:**
The 0.35 and 0.70 thresholds that turn a score into a recommendation are in the policy file — not baked into the model code. This means the thresholds can be updated in configuration without retraining the model. The decision record stores `ref_data_sha256` to prove which policy version was used.

**Known limits (read these aloud):**
- The model uses departure **day**, not the exact flight time — a morning flight vs evening flight on the same day look the same
- No passenger history — the model doesn't know if this passenger has disputed refunds before
- Synthetic training data — the model was trained on fake data, not real airline disputes

---

## Slide 16 - Lab 2: Publish the Model, Deploy the Endpoint

**Your mission:**

1. Run `python3 day8/scripts/publish_model.py` — this uploads `model.tar.gz` to S3. Run it twice: the second run is a no-op (already published, same bytes).
2. Redeploy with `ModelVersion=refund-risk-v1` — this creates the SageMaker endpoint. Takes about 5 minutes. While it builds, start Lab 3.
3. Verify `EP` and `MV` are set in `env.sh`. Run `describe-endpoint` to confirm `InService`, 2048 MB, `MaxConcurrency 5`.
4. Run `invoke_model.py` — call 1 is cold (measure the time), calls 2–3 are warm. Record the cold start time in your Lab 1 budget.
5. Try `--leak` — should get `ModelError` (refused).

**Time:** 25 min | **Who:** Everyone, standard sandbox

---

## Slide 17 - Lab 2: Step-by-Step Playbook

**Step 1 — Publish the model (run twice):**
```bash
python3 day8/scripts/publish_model.py
python3 day8/scripts/publish_model.py  # second run: no-op
```
**Expected:** `published 1180 bytes (sha256 14495e047bb4…)` · then `already published, same bytes`

**Step 2 — Deploy the endpoint (~5 min):**
```bash
cd day8 && sam deploy --stack-name $S $F --parameter-overrides \
  LearnerId=$L CodeVersion=$(git rev-parse --short HEAD) \
  ModelVersion=refund-risk-v1
```
**Expected:** `Successfully created/updated stack (about 4–6 min)`

**What changes in this deploy:**
- `RiskModel` resource is created (tells SageMaker where to find model.tar.gz)
- `RiskEndpointConfig` is created (2048MB, MaxConcurrency 5)
- `RiskEndpoint` is created (`accelya-m8-<id>-refund-risk`)
- Lambda environment variable `MODEL_VERSION` is set to `refund-risk-v1`
- Lambda IAM role gets `sagemaker:InvokeEndpoint` permission

**Step 3 — Check status:**
```bash
source day8/scripts/env.sh <id>
aws sagemaker describe-endpoint --endpoint-name $EP --query \
  '[EndpointStatus,…ServerlessConfig.MemorySizeInMB,…MaxConcurrency]'
```
**Expected:** `EP=accelya-m8-<id>-refund-risk · MV=refund-risk-v1 · InService · 2048 · 5`

**Step 4 — Call it cold then warm:**
```bash
python3 day8/scripts/invoke_model.py
```
**Expected:** Call 1: 5–8 seconds (cold start). Calls 2, 3: about 220ms.

**Step 5 — Test the leak:**
```bash
python3 day8/scripts/invoke_model.py --leak
```
**Expected:** `ModelError: refused, never scored`

---

## Slide 18 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- `publish_model.py` ran twice: published, then "already published, same bytes"
- `describe-endpoint`: `InService`, 2048 MB, `MaxConcurrency 5`
- Cold and warm times written into `m8-lab1-<you>.md`
- `--leak` refused with `ModelError`
- Pushed: `m8 lab1` (and Lab 3 started while endpoint was building)

**Common problems and fixes:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `REFUSED: … different bytes` | You edited `model.json` or `inference.py` | Versions are immutable: `git checkout day8/model` to restore |
| `CREATE_FAILED RiskModel … model.tar.gz` | You deployed before publishing the model | Run `publish_model.py` first, then deploy |
| `EP=none` after deploy | `ModelVersion` wasn't in `--parameter-overrides` | Add `ModelVersion=refund-risk-v1` and deploy again |
| `call 1: ModelNotReadyException` | Endpoint still starting up | Wait a moment and call again; `ModelError` instead = container error (check log group) |

---

## Slide 19 - Part 3 Intro: Features and Bands

**Part 3 covers:**
- How `risk.py` converts an event into 4 numbers (features)
- How the 4 numbers become a score (0–1 probability)
- How the score becomes a recommendation (auto_approve / manual_review / reject_suggested)
- How the recommendation becomes a final decision
- Lab 3: write `risk.py` and pass all 23 test cases

**Key design principle:** `risk.py` is a **pure function** — like `decide()` from Day 7. No AWS calls, no clocks, no logs, no side effects. Same inputs → same output every time.

---

## Slide 20 - Concept 6: Score → Recommendation → Decision

**The core design rule:** "The model can hold a refund for a human. It can never refuse one."

This means:
- If the model says "this is risky" → the decision becomes MANUAL_REVIEW (a human decides)
- The model NEVER returns "REJECT" — rejecting still requires a human to confirm
- If the model can't answer → also MANUAL_REVIEW (never silently approve without a score)

**Only APPROVE gets scored:**
`decide()` runs first as normal. If the result is anything OTHER than APPROVE (REJECT, R-STALE, R-NOSHOW, etc.), the model is NOT called — no cost, no latency, no risk of failure. The rules' decision stands.

Only when `decide()` says APPROVE does the model get asked: "is this safe to auto-approve?"

---

### The Three-Stage Pipeline

**Stage 1 — Score:** risk.py calls the model and gets back a number between 0 and 1.

**Stage 2 — Recommend:** The score is compared against two thresholds from `policy.json`:
- Score < 0.35 → `auto_approve` (safe, let it through)
- Score 0.35 to 0.70 → `manual_review` (uncertain, hold for human)
- Score ≥ 0.70 → `reject_suggested` (looks risky, flag for human — but human decides)

**Stage 3 — Apply:** The recommendation is applied to the decision:
- `auto_approve` → decision stays APPROVE, unchanged
- `manual_review` → decision changes to MANUAL_REVIEW, rule ID = `R-RISK`
- `reject_suggested` → decision changes to MANUAL_REVIEW, rule ID = `R-RISKHIGH` (human still decides whether to actually reject)
- `no_model` (model failed/unavailable) → decision changes to MANUAL_REVIEW, rule ID = `R-NOMODEL`

**All MANUAL_REVIEW outcomes move the ticket to REVIEW state** in the same DynamoDB transaction as Day 7 (step 5f).

**Why REJECT_SUGGESTED doesn't mean REJECT:**
The model says "this looks suspicious." But a human should decide whether it's actually a fraudulent attempt or a legitimate refund that looks unusual. The model can hold it — it can never refuse the passenger's refund.

**Broken scores aren't banded:**
If the model returns a negative number, a number > 1, or NaN (not a number), the banding doesn't apply. Instead: `no_model` → MANUAL_REVIEW. A negative score would incorrectly fall into the `auto_approve` band if you just compared with 0.35 — that's why the range check happens FIRST.

**Replays aren't re-scored:**
If the event was already decided and committed, a replay reuses the stored score — it doesn't call the model again. Zero cost for replays.

---

## Slide 21 - Concept 7: Golden Cases

**Three example test cases from `day8/data/risk_cases.json`:**

**Case 1 — `f4_after_departure_day_started`:**
- Cancellation timestamp: `2026-12-15T09:00Z`
- Journey date: `2026-12-15` (same day!)
- `log_hours` calculation: The passenger cancelled AFTER the departure day already started. Hours to departure = 0 (can't be negative). `ln(1 + 0) = 0`.
- Expected: `log_hours = 0.0` — not a negative number, floored at zero

**Case 2 — `f6_ratio_rounded_4dp_booking_date`:**
- Fare: `33333.33 / 50000 = 0.6667` (ratio rounded to 4 decimal places)
- Event says journey_date = `12-20` but booking says `12-15`
- The **booking's** date is the truth — not what the event says
- `log_hours = 5.4848` — using the booking's date, not the event's

**Case 3 — `r3_manual_review_0_35`:**
- Score = `0.35` — exactly at the boundary between `auto_approve` and `manual_review`
- The band `manual_review` starts AT the threshold: score ≥ 0.35 → manual_review
- `0.35 >= 0.35` → `manual_review` — not `auto_approve`

**The 4 groups of tests (23 total):**
| Group | Cases | What they test |
|-------|-------|----------------|
| `features` | 6 | Correct feature calculation: ratio per currency, hours floored at 0, booking date used, 4 decimal places |
| `recommend` | 10 | Both band boundaries from both sides (0.3499 vs 0.35 vs 0.3501); negative, >1, NaN → no_model |
| `apply` | 5 | Each recommendation applied correctly; ValueError for unknown recommendation |
| `should_score` | 2 | Only APPROVE returns True; R-HIGHVALUE returns False |

---

## Slide 22 - Lab 3: risk.py — Features, Bands, Decisions

**Your mission:**

1. Use AI assistant to write `day8/src/decider/risk.py` — the docstring is the full specification
2. Run `python3 day8/tests/run_tests.py` — each failing case names the rule and why it failed
3. Reach **risk 23/23**
4. Commit and push with message `m8 lab3: <you> risk 23/23`
5. Your SageMaker endpoint should be `InService` by now — finish Lab 2's remaining steps

**Stretch:** Score the 7 stories of Lab 4 by hand using the model card formula. Which event's score sits closest to a band edge?

**Time:** 25 min | **Who:** Pairs, local only (no AWS needed)

---

## Slide 23 - Lab 3: Checkpoint Before Part 4

**You're ready if:**
- `run_tests.py`: `risk 23/23`
- No `float` in band comparisons — use `Decimal(str(score))` for exact comparison
- `log_hours` computed from the **booking's** `journey_date`, floored at 0
- `apply()` never returns REJECT (only APPROVE or MANUAL_REVIEW)
- Pushed: `m8 lab3: <you> risk 23/23`

**Common mistakes:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `f6: log_hours 5.6 not 5.4848` | Used event's `journey_date` instead of booking's | The booking record is the truth — always use its date |
| `f4: math domain error` | Negative hours passed to `log1p` | Floor hours at 0 before computing `ln(1 + hours)` |
| `r8: auto_approve for −0.1` | Score not validated before banding | Check: score must be a finite number in [0, 1], else `no_model` |
| `a_approve: no ValueError` | Unknown recommendation fell through to APPROVE | Raise `ValueError` for any recommendation not in the known set |

---

## Slide 24 - Part 4 Intro: The Model in the Decision

**What is `assess()`?**
`assess()` is a new function that wraps the model call. It's like a receptionist: it prepares the features, makes the model call, interprets the result, handles failures, and returns a final recommendation.

**Part 4 covers:**
- The complete picture of step 5e with the model call
- EMF — how log lines automatically become metrics
- What data goes where (logs vs S3 vs notifications)
- Demo 2 and Lab 4

---

## Slide 25 - Concept 8: Step 5e, End to End

**The complete flow when `decide()` returns APPROVE:**

```
decide() runs rules → returns APPROVE?
    ↓
should_score() checks: is this an APPROVE?
    ↓
features() computes 4 numbers from event + ticket + booking
    ↓
scorer.py makes ONE model call (1s connect + 2s read timeout)
    ↓
recommend() converts score (0-1) to recommendation string
    ↓
apply() converts recommendation to final decision
    ↓
EMF log line written: inference.scored + _aws metric block
    ↓
emitter.inference() saves features+score to S3 inference/ folder
    ↓
Day 7 continues: 5f commit → 5g emit → 5h mark
```

**If the model call fails:**
```
scorer.py call fails → raises ModelUnavailable(error_code)
    ↓
WARNING log line: inference.failed + error_code + _aws block
    ↓
recommend() returns "no_model" → apply() → MANUAL_REVIEW R-NOMODEL
    ↓
emitter.inference() still called (with score=null, error_code) to S3
    ↓
Day 7 continues: 5f commit → 5g emit → 5h mark
```

**Key rules:**

- **Only APPROVE is scored:** Every other outcome (REJECT, R-STALE, R-NOSHOW, etc.) skips the model call entirely — zero cost, zero latency
- **One call per record:** On a conflict retry, the stored features are reused — the model is not called again if the result was already APPROVE with the same features
- **The pin is checked:** `scorer.py` compares the endpoint's `model_version` response against the `MODEL_VERSION` environment variable. If they don't match → `version_mismatch` → R-NOMODEL
- **R-NOMODEL is a decision, not an exception:** It's stored and emitted like any other decision. It doesn't raise, so SQS doesn't retry it — the human reviewer will see it
- **Who writes what:** `scorer.py` and `emitter.inference()` are provided. `risk.py` (features, recommend, apply) and `assess()` (the orchestration) and `emf.py` (the metric fields) are yours.

---

## Slide 26 - Concept 9: EMF and Contract v1.3

**What is EMF (Embedded Metric Format)?**

EMF is a technique where a special block of JSON is embedded inside a CloudWatch log line. When CloudWatch reads this line, it extracts the metric values from the `_aws` block and creates actual metrics — with zero extra API calls.

**The special `_aws` block:**

```json
{
  "ts": "…Z", "level": "INFO", "message": "inference.scored",
  "correlation_id": "jr23-d8-001-…", "event_id": "evt-…-01",
  "recommendation": "manual_review", "model_version": "refund-risk-v1",
  "inference_ms": 44.8, "recommendation_count": 1,
  "_aws": {
    "Timestamp": 1796…,
    "CloudWatchMetrics": [{
      "Namespace": "Accelya/Refunds",
      "Dimensions": [["recommendation"], ["model_version", "recommendation"]],
      "Metrics": [
        {"Name": "recommendation_count", "Unit": "Count"},
        {"Name": "inference_ms", "Unit": "Milliseconds"}
      ]
    }]
  }
}
```

**What CloudWatch sees in this line:**
- It reads the `_aws` block automatically
- Creates two metrics: `recommendation_count` (how many times each recommendation type occurred) and `inference_ms` (how long each model call took)
- The `Dimensions` field creates groupings: you can see metrics broken down by recommendation type, or by both model version and recommendation type

**Contract v1.3 — the new required fields:**
Version 1.2 of the logging contract didn't allow `_aws` blocks — it would reject the line. v1.3 adds five new allowed fields: `model_version`, `recommendation`, `inference_ms`, `recommendation_count`, and `_aws`. Without v1.3, this log line would fail validation.

**Mandatory fields on inference lines:**
- `event_id` — which event this call was for
- `model_version` — which model answered
- `recommendation` — what the model recommended
- `inference_ms` — how long it took

**Low-cardinality dimensions:**
"Cardinality" means "how many unique values a field can have." `recommendation` has only 4 possible values (auto_approve, manual_review, reject_suggested, no_model). `model_version` has only a few versions. These are low-cardinality dimensions — perfect for metrics.

A `pnr` dimension would be wrong: there are thousands of unique PNRs, creating thousands of separate metric series — each billed separately by CloudWatch. A billing nightmare.

**`inference.failed` also carries EMF:**
When the model call fails, the `inference.failed` log line also has the `_aws` block — with `recommendation=no_model`. This means the metric for "no model responses" is also tracked automatically.

---

## Slide 27 - Concept 10: What Goes Where

**Three destinations for the model call's data, each with a different job:**

**Destination 1 — CloudWatch Logs (v1.3): Who did what and how long it took**
- `event_id`, `correlation_id` — which event, which run
- `model_version` — which model answered
- `recommendation` — what it recommended
- `inference_ms` — how long it took
- `error_type`, `error_code` — what failed if it did
- **Never logs:** the features, the score, the fare amount, any name

**Destination 2 — S3 `inference/` folder: Evidence for learning and auditing**
- The four features (amount_ratio, log_hours, family_business, family_saver)
- The score (0.0 to 1.0)
- The recommendation
- The model version
- The inference time
- **Purpose:** This is the evidence for H7 — comparing reviewer outcomes against model recommendations. Over time, this data shows whether the model is making good or bad calls.

**Destination 3 — S3 `decisions/` folder: What was decided and by what**
- The final decision (APPROVE, REJECT, MANUAL_REVIEW)
- The rule that was applied
- The refund amount
- The `risk` field: recommendation class and score
- The pins: `rules_sha256`, `code_version`, `ref_data_sha256`, `model_version`

**The rule about what NEVER goes in logs:**
- Features — because they're derived data that could help reverse-engineer the event
- The score — same reason
- Fare amounts — sensitive financial data
- Passenger names — PII

**Why S3 keeps the features:**
H7 (a human review step in the course outline) joins the model's recommendation against what the human reviewer actually decided. Over time, this builds a dataset that shows: "the model said risky, but the human approved — was the model right?" This is how the next model version gets better.

**At-least-once applies to Firehose too:**
Firehose may write the same line twice (like all AWS services — at-least-once). Readers of the S3 inference data deduplicate on `event_id`, so duplicates are harmless.

---

## Slide 28 - Demo 2: Seven Stories Through Your Decider

**The instructor shows:**

**Step 1 — Deploy with same model version:**
```bash
sam deploy … ModelVersion=refund-risk-v1 CodeVersion=$(git rev-parse --short HEAD)
aws lambda get-function-configuration --function-name $FN …
```
**Expected:** `CODE_VERSION = <your sha>` · `MODEL_VERSION = refund-risk-v1` · `MODEL_TIMEOUT_MS = 2000`

**Step 2 — Warm the endpoint, publish stories:**
```bash
python3 day8/scripts/invoke_model.py --warm
python3 day8/scripts/publish_events.py --run $L-d8-001
```
- `--warm` — Makes one call to the endpoint to start the container (prevents cold start during the real test)
- `--run $L-d8-001` — Publishes 7 test events, 6 via API Gateway

**Expected:** `7 events, 6 via the API: HTTP 200: 6`

**Step 3 — Check all stories:**
```bash
sleep 30; python3 day8/scripts/lambda_logs.py 10 \
  | python3 day8/scripts/check_decisions.py $L-d8-001
```
**Expected:** `7/7 ALL AS EXPECTED`

**Step 4 — Check contract:**
```bash
lambda_logs.py 10 | python3 day2/scripts/check_logs.py
```
**Expected:** `v1.3 · CONFORMANT` — the new fields pass validation

**Step 5 — Check the metric:**
```bash
python3 day8/scripts/metrics.py 15
```
- `metrics.py 15` — Queries CloudWatch metrics for the last 15 minutes

**Expected:** `PutMetricData allowed: no` · `counts per class` — the metric exists, created purely from EMF log lines, no direct API call

**Step 6 — Check inbox and S3:**
```bash
python3 day8/scripts/inbox.py $INBOX
aws s3 cp s3://$B/<inference key> - | gunzip | head -1
```
**Expected:** `R-RISK, R-RISKHIGH, R-HIGHVALUE` · `features + score, no names`

---

## Slide 29 - Lab 4: The Model in Your Decider

**Your mission:**

1. Use AI assistant to write `metric_fields()` in `emf.py` and `assess()` in `handler.py` — the docstrings are the spec
2. Run `run_tests.py` until `decide 24/24`, `risk 23/23`, `decider 35/35` → push
3. Redeploy with the same `ModelVersion`; verify `CODE_VERSION`, `MODEL_VERSION`, and `MODEL_TIMEOUT_MS` on the Lambda
4. Warm the endpoint, publish `d8-001`, verify: `7/7`, `CONFORMANT`, metric with no `PutMetricData`, inbox 3, one inference record in S3

**Time:** 40 min | **Who:** Everyone, standard sandbox

---

## Slide 30 - Lab 4: Step-by-Step Playbook

**Step 1 — Run tests, push:**
```bash
python3 day8/tests/run_tests.py
git add day8 && git commit -m "m8 lab4: $L decider 35/35" && git push
```
**Expected:** `decide 24/24, risk 23/23, decider 35/35 -> READY TO DEPLOY`

**Step 2 — Redeploy with same model pin:**
```bash
sam deploy … ModelVersion=refund-risk-v1
aws lambda get-function-configuration --function-name $FN --query \
  'Environment.Variables.[CODE_VERSION,MODEL_VERSION,MODEL_TIMEOUT_MS]'
```
**Expected:** `<your sha>` · `refund-risk-v1` · `2000`

**Step 3 — Warm, publish, check:**
```bash
python3 day8/scripts/invoke_model.py --warm
python3 day8/scripts/publish_events.py --run $L-d8-001
sleep 30; lambda_logs.py 10 | check_decisions.py $L-d8-001
```
**Expected:** `7/7 ALL AS EXPECTED`

**Step 4 — Check contract and one inference line:**
```bash
lambda_logs.py 10 | check_logs.py
lambda_logs.py 10 | grep '"inference.scored"' | head -1
```
**Expected:** `v1.3 CONFORMANT` · the log line with its `_aws` block visible

**Step 5 — Metric and inbox:**
```bash
python3 day8/scripts/metrics.py 15
python3 day8/scripts/inbox.py $INBOX
```
**Expected:** `PutMetricData: no` · `3 reviews, masked`

**Step 6 — Read one inference record from S3:**
```bash
sleep 60; aws s3 ls s3://$B/inference/ --recursive …
aws s3 cp s3://$B/<key> - | gunzip | head -1
```
**Expected:** JSON with features, score, recommendation — no names, no amounts

---

## Slide 31 - Lab 4: Checkpoint Before Part 5

**You're ready if:**
- `run_tests.py`: `decider 35/35`
- `MODEL_VERSION` on function = `refund-risk-v1`, endpoint not `none`
- `check_decisions.py`: `7/7 ALL AS EXPECTED`
- `check_logs.py`: `v1.3 CONFORMANT`
- `metrics.py`: `PutMetricData no`, a count per recommendation class
- Inbox: 3 reviews

**Common mistakes:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `low: got MANUAL_REVIEW R-NOMODEL` | Endpoint was cold, call timed out | Check `error_code` in `inference.failed` — run `--warm` before publishing, use a new run ID |
| `highvalue: UNEXPECTED inference.scored` | `assess()` called for non-APPROVE decisions | `assess()` should only run when `should_score(d)` returns True |
| `check_logs: 'inference.scored' record without 'model_version'` | `metric_fields()` output not merged into `extra=` | Ensure all EMF fields are merged into the log call's `extra` dict |
| `metrics.py: no metrics yet` | `_aws` block not at top level of the JSON line | `_aws` must be a top-level field in the log JSON, not nested inside `extra` or another field |

---

## Slide 32 - Part 5 Intro: The Fallback

**Why this part matters:**
The model is a network service. Networks fail. Endpoints go cold. Credentials expire. Bugs happen. When any of this occurs, the decider must still make a decision — safely, once, and in a way that the monitoring can see.

**The design philosophy:**
- **Never approve blind** — if the model can't score, don't approve
- **Never refuse** — the model can't reject either; a human decides
- **Never lose** — every failure is stored, emitted, and counted in metrics
- **Never retry the model** — the budget doesn't have time for it

---

## Slide 33 - Concept 11: Every Way the Model Goes Missing

**Nine failure modes — all become the same safe answer:**

The Day 7 question was "can a retry fix it?" For model calls, a second question is "can we wait for a retry?" Answer: no — the 30-second function timeout doesn't allow it.

**All nine failure types and what they mean:**

| Error Code | Error Type | What happened in plain English |
|------------|-----------|-------------------------------|
| `not_deployed` | `ModelNotDeployed` | No endpoint exists — `ModelVersion=none` was deployed. The Lambda knows the endpoint isn't there. |
| `deadline` | `DeadlineNear` | Less than 8 seconds left in the Lambda's time budget — skipping the model call entirely is the safe choice |
| `timeout` | `ReadTimeoutError` | The model call took longer than the 1s+2s budget. The endpoint was cold or slow. |
| `not_ready` | `ModelNotReadyException` | AWS is still provisioning the endpoint container — it's not ready to serve requests yet. |
| `throttled` | `ClientError` (429) | More than 5 simultaneous calls were made — the endpoint's `MaxConcurrency` was exceeded. |
| `endpoint_error` | `ClientError` (500) | The endpoint's container crashed or returned an error response. |
| `unreachable` | `EndpointConnectionError` | Network issue — the Lambda couldn't even reach the endpoint (DNS, VPC, etc.) |
| `bad_response` | `BadModelResponse` | The model returned a response, but the score was missing, negative, > 1, or not a number. |
| `version_mismatch` | `ModelVersionMismatch` | The endpoint answered as `refund-risk-v2` but the Lambda is pinned to `refund-risk-v1` — wrong model. |

**All nine produce the same result:**
- `MANUAL_REVIEW` with rule `R-NOMODEL`
- A `WARNING` log line: `inference.failed` with the specific `error_code` and `error_type`
- `recommendation = no_model` in the EMF metric
- The decision is stored and emitted normally — goes to the reviewer's inbox

**Why not retry:**
- No room in the time budget — three retries would take 9 seconds per record, too much
- If the endpoint is cold, the next call will also be cold — retrying just wastes more time

**Why not approve:**
- Approving without a score opens a door: an attacker could DoS the endpoint to get approvals through
- A missing model is a signal that something is wrong — don't proceed anyway

**Why not reject:**
- The endpoint being down is our technical failure, not the passenger's fault
- Rejecting would punish the passenger for our infrastructure problem

**Why not lose:**
- Every failed call is stored (idempotency table), emitted (S3 + SNS), and counted (EMF metric)
- Day 9 will build an alarm on `no_model > 0`

**Out of time ≠ no model:**
If less than 5 seconds remain, the Lambda doesn't even try to decide — it returns the event record to SQS (`out_of_time`). The next Lambda instance has a fresh 30-second window. This is different from "no model available" — no decision is made, but nothing is stored either.

---

## Slide 34 - Demo 3: A Model That Can't Answer

**The instructor deploys with a 1-millisecond timeout — forcing every model call to time out:**

**Step 1 — Deploy with ModelTimeoutMs=1:**
```bash
sam deploy … ModelVersion=refund-risk-v1 ModelTimeoutMs=1
```
- `ModelTimeoutMs=1` — Sets the model read timeout to 1 millisecond — effectively impossible for any call to succeed

**Expected:** `MODEL_TIMEOUT_MS = 1` on the Lambda config

**Step 2 — Publish 5 fallback test stories:**
```bash
python3 day8/scripts/publish_events.py --run $L-d8-002 --fallback
```
- `--fallback` — Publishes a test set designed to exercise the fallback path

**Expected:** `5 events: HTTP 200: 5`

**Step 3 — Check decisions:**
```bash
sleep 30; lambda_logs.py 10 | check_decisions.py $L-d8-002
```
**Expected:** `5/5` — the three scored events (low, saver, watch) get `R-NOMODEL`; the non-scored ones (highvalue, noshow) are unchanged (still handled by Day 7's rules)

**Step 4 — Inspect the failure lines:**
```bash
lambda_logs.py 10 | grep '"inference.failed"' | head -1
lambda_logs.py 10 | grep '"refund.decided"' | grep "$L-d8-002" | grep -c R-NOMODEL
```
**Expected:** `WARNING · timeout` · `exactly 3` R-NOMODEL decisions

**Step 5 — Check inbox and metrics:**
```bash
python3 day8/scripts/inbox.py $INBOX
python3 day8/scripts/metrics.py 30
```
**Expected:** `3 × R-NOMODEL + R-HIGHVALUE` · `no_model` visible in the aggregate metric

---

## Slide 35 - Lab 5: The Fallback, Then Review and Clean Up

**Your mission:**

1. Redeploy with `ModelTimeoutMs=1`. Publish run `d8-002` with `--fallback`. Expect: `5/5` stories, three `R-NOMODEL`, nothing retried.
2. Count this run's `R-NOMODEL` decisions (exactly 3). The metric shows the aggregate across all runs — the log count confirms this specific run.
3. Restore `ModelTimeoutMs=2000` and verify on the Lambda.
4. Review a neighbour's branch with `day8/reviews/m8-review.template.md`. Contract v1.3 conformance is mandatory.
5. Run cleanup. Verify left-overs check prints nothing.

**Stretch:** Set `ModelTimeoutMs=2000` but `MaxConcurrency=1` and publish 10 approvals at once. Which `error_code` appears? (Should be `throttled`)

**Time:** 25 min | **Who:** Pairs, standard sandbox

---

## Slide 36 - Lab 5: Step-by-Step Playbook

**Step 1 — Deploy with 1ms timeout:**
```bash
sam deploy … ModelVersion=refund-risk-v1 ModelTimeoutMs=1
```
**Expected:** ~1 minute — only the Lambda environment variable changes

**Step 2 — Publish and mark:**
```bash
python3 day8/scripts/publish_events.py --run $L-d8-002 --fallback
sleep 30; lambda_logs.py 10 | check_decisions.py $L-d8-002
```
**Expected:** `5/5` · `three R-NOMODEL` · `highvalue, noshow unchanged`

**Step 3 — Evidence for this run:**
```bash
lambda_logs.py 10 | grep '"refund.decided"' | grep "$L-d8-002" | grep -c R-NOMODEL
python3 day8/scripts/inbox.py $INBOX
python3 day8/scripts/metrics.py 30
```
**Expected:** `exactly 3` · `4 reviews` · `no_model in the aggregate`

**Step 4 — Restore the timeout:**
```bash
sam deploy … ModelVersion=refund-risk-v1 ModelTimeoutMs=2000
aws lambda get-function-configuration --function-name $FN --query …
```
**Expected:** `MODEL_TIMEOUT_MS = 2000` — restored. If left out, `sam deploy` keeps the last value (1), so always pass explicitly.

**Step 5 — Review and clean up:**
```bash
cp day8/reviews/m8-review.template.md day8/reviews/m8-review-$L.md
git add day8/reviews && git commit -m "m8 lab5: $L review" && git push
bash day8/scripts/cleanup_day8.sh $L
```
**Expected:** `Left-overs check (should print nothing)` · `Done.`

---

## Slide 37 - Review: Anti-Patterns (Five Things We'll Catch)

**Anti-Pattern 01 — Approve when the model is down:**

```python
except Exception: return d  # keep the APPROVE
```

**What it looks like:** "If the model call fails, just return the APPROVE decision anyway — the passenger shouldn't be blocked by our tech problem."

**Why it goes wrong:** An attacker (or an unlucky scenario) could slow or crash the model endpoint. Every APPROVE would then go through without a risk score — the exact refunds you wanted to screen are now rubber-stamped. Silent approval is a backdoor.

**Do this instead:** `R-NOMODEL` → MANUAL_REVIEW. A human finishes the decision. The door stays closed.

---

**Anti-Pattern 02 — Retry the model call:**

```python
# boto3 default retries, or a loop around invoke_endpoint
```

**What it looks like:** Retry the model call 2–3 times inside the Lambda to handle transient failures.

**Why it goes wrong:** Each retry takes up to 3 seconds. Three retries = 9 seconds per record × 5 records = 45 seconds — exceeding the 30-second function timeout. And if the endpoint is cold or down, each retry fails the same way — just wasted time.

**Do this instead:** One call, one bounded timeout (1s connect + 2s read). If it fails → R-NOMODEL. The fallback IS the retry — a human takes over instead of another machine attempt.

---

**Anti-Pattern 03 — Log the features and score:**

```python
logger.info('scored', extra={'features': f, 'score': s})
```

**What it looks like:** Include the model's input features and output score in the log line — helpful for debugging.

**Why it goes wrong:** Logs have more readers than you think — other engineers, audit tools, possibly external log processors. Features and scores are sensitive data that shouldn't be in log lines (per the privacy rules). The correct place for features+score is S3 (`inference/` folder), which is a controlled storage area with the right access controls.

**Do this instead:** Log only identifiers: `event_id`, `correlation_id`, `model_version`, `recommendation`, `inference_ms`. Send features and scores to S3 only.

---

**Anti-Pattern 04 — Use `pnr` as a metric dimension:**

```python
Dimensions: [["pnr"], …]  # 'to see each booking'
```

**What it looks like:** Track metrics per PNR so you can see per-booking patterns.

**Why it goes wrong:** Every unique PNR creates a separate metric series in CloudWatch. Thousands of PNRs = thousands of metrics = a huge CloudWatch bill. Metrics are for aggregated patterns, not per-entity tracking. Per-entity data belongs in the S3 inference records.

**Do this instead:** Use only `recommendation` and `model_version` as dimensions — they have only a few possible values (low cardinality). The S3 inference records have the per-event detail.

---

**Anti-Pattern 05 — Score every decision:**

```python
# call the model before decide(), for every event
```

**What it looks like:** Run the risk model on every event to get risk scores for everything — REJECT, STALE, HIGHVALUE, everything.

**Why it goes wrong:** Every model call costs money and takes time. Most decisions (REJECT, R-STALE, R-NOSHOW) don't need a risk score — they're already decided by rules. Calling the model for them wastes resources, adds latency, and introduces a cold start risk for no benefit.

**Do this instead:** Call the model only for APPROVE decisions (`should_score(d)`). Rules-only decisions cost nothing and can never go cold.

---

## Slide 38 - Review: Before You Leave the Room

**Final checklist:**

```bash
python3 day8/tests/run_tests.py | tail -1
# Expected: Day 8: decide 24/24, risk 23/23, decider 35/35 -> READY TO DEPLOY

bash day8/scripts/cleanup_day8.sh $L
# Expected: Left-overs check (should print nothing): Done.

git status
# Expected: nothing unpushed
```

**What `cleanup_day8.sh` deletes:**
- SageMaker endpoint (`accelya-m8-<id>-refund-risk`)
- SageMaker endpoint configuration
- SageMaker model resource
- The full CloudFormation stack: Lambda, DynamoDB tables, SQS queues, SNS topics, Firehose streams, API Gateway, CloudWatch Alarms, S3 bucket contents, IAM roles

**Why cleanup matters for Day 9:** The sandbox only allows one endpoint. If you don't delete today's endpoint, you can't create a new one tomorrow.

**Deliverables for today:**
- Lab 1: Model hosting chosen on six criteria with the time budget filled in
- Lab 2: Endpoint `InService`, cold and warm times measured, `--leak` refused
- Lab 3: `risk 23/23`
- Lab 4: `decider 35/35`, `7/7` stories, `v1.3 CONFORMANT`, metric via EMF
- Lab 5: `5/5` fallback stories, three `R-NOMODEL`, review pushed, cleanup clean

---

## Slide 39 - Day 8 → Day 9

**What comes next — Day 9: Observability, Security & Cost Optimisation**

Day 9 makes the whole system production-ready — across everything built on Days 6, 7, and 8.

**Three things Day 9 covers:**

| What | Plain English meaning |
|------|----------------------|
| **Watch it** | Build a CloudWatch Dashboard showing queue depth, oldest message age, DLQ count, and inference errors — with alarms on thresholds that actually mean something |
| **Debug it** | The trainer intentionally breaks something in a deployed system. You find the problem using only CloudWatch Logs and metrics — without opening any code |
| **Lock and cost it** | Tighten every IAM role to the minimum required permissions. Check what SageMaker concurrency, CloudWatch log ingestion, and S3 storage actually cost |

**Day 9 input:** Today's `day8` branch. Nothing in AWS needs to survive — Day 9 redeploys fresh.

---

## Slide 40 - Day 8: Wrapped

**Summary of what you accomplished today:**

**You Shipped:**
- A versioned model artefact (`model.tar.gz`) published to S3
- A SageMaker Serverless Inference endpoint (`accelya-m8-<id>-refund-risk`)
- Measured the cold start and warm response times

**You Decided:**
- `risk.py` converts scores to decisions: 23/23 test cases
- `handler.py` integrates the model into step 5e: 35/35 tests
- 7 stories processed correctly with the model in the loop

**You Fell Back:**
- With `ModelTimeoutMs=1`: all model calls failed → all APPROVE decisions became `R-NOMODEL` → all sent to reviewer inbox
- Nothing was approved without a score
- The metric showed `no_model` counts correctly

**Core principle of Day 8:**
_"Ask the model. Never wait on it."_
- A model call is made for APPROVE decisions, within a strict 3-second budget
- If the model can't answer, the decision goes to a human — never approved blindly
- Every model call leaves a trail: the score and features in S3, the metric in CloudWatch, the log line for debugging

---

## Key Terms Glossary

| Term | Simple Explanation |
|------|-------------------|
| **SageMaker** | AWS's machine learning platform — train and host AI models |
| **Serverless Inference** | SageMaker endpoint that scales to zero when idle; starts up on demand |
| **Endpoint** | A web address where a hosted model receives prediction requests |
| **Model artefact** | Packaged model file (`model.tar.gz`) — code + data ready to serve |
| **Pinned version** | Recording exactly which model version answered each decision |
| **Cold start** | Delay when a serverless endpoint starts up after being idle (5–8s) |
| **Warm call** | Fast response when the endpoint container is already running (~40ms) |
| **Time budget** | Maximum time allowed for a model call (1s connect + 2s read = 3s) |
| **Visibility timeout** | How long SQS hides a message from other consumers while Lambda processes it |
| **EMF** | Embedded Metric Format — metrics embedded inside CloudWatch log lines |
| **`_aws` block** | Special JSON block in a log line that CloudWatch reads to create metrics |
| **Dimension** | A label on a metric for grouping (e.g., by `recommendation` type) |
| **Cardinality** | How many unique values a field has — low = good for metrics, high = expensive |
| **Logistic regression** | Simple AI model type: outputs a probability (0–1) using a mathematical formula |
| **Feature** | An input number the model uses to make its prediction (4 features here) |
| **Score** | The model's output — a probability between 0 and 1 |
| **Recommendation** | The band name derived from the score (auto_approve/manual_review/reject_suggested) |
| **R-NOMODEL** | Rule ID: model couldn't answer → decision becomes MANUAL_REVIEW |
| **R-RISK** | Rule ID: model said manual_review → decision becomes MANUAL_REVIEW |
| **R-RISKHIGH** | Rule ID: model suggested reject → human decides → MANUAL_REVIEW |
| **ESM** | Event Source Mapping — connects SQS to Lambda, controls batch size and concurrency |
| **`MaxConcurrency`** | Max simultaneous calls an endpoint handles; extra calls get `ThrottlingException` |
| **`ThrottlingException`** | AWS error: too many concurrent requests to a limited-capacity endpoint |
| **`ModelNotReadyException`** | AWS error: the endpoint container is still starting up |
| **`ModelDataUrl`** | S3 path where SageMaker finds the `model.tar.gz` file |
| **`publish_model.py`** | Script that packages and uploads `model.tar.gz` to S3 with a sha256 hash check |
| **`invoke_model.py`** | Script that calls the SageMaker endpoint and prints the response |
| **`should_score()`** | Function that returns True only when `decide()` returns APPROVE |
| **`assess()`** | Function that orchestrates the model call inside step 5e |
| **`risk.py`** | Module you write: features(), recommend(), apply() — pure functions |
| **`emf.py`** | Module you write: `metric_fields()` that formats the EMF log fields |
| **`scorer.py`** | Provided module: makes the actual HTTPS call to the SageMaker endpoint |
| **`emitter.inference()`** | Provided module: saves inference record (features+score) to S3 |
| **SigV4** | AWS Signature Version 4 — the authentication method used to call SageMaker |
| **`quota`/`threshold`** | Amount limits used in policy.json (0.35 and 0.70 for score bands) |
| **PSS** | Passenger Service System — the airline's main booking management software |
| **H5/H7** | Human review steps in the course outline (H5 = model version change, H7 = model performance review) |
