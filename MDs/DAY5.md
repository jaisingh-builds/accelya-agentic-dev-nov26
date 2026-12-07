# DAY 5 - Module 5: Agentic Development Using AWS
### Topic: One Container, One Table, One Answer
**Prepared for:** Accelya Kale | **Delivered by:** Jai Singh | **Date:** Fri 27 Nov, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 5 is about:**

Day 4's Lambda wrote clean records to `validated/` as CSV files. Today those files become a **queryable table** in the cloud, and finance gets answers about which airline agencies have not paid.

Three things happen today:

1. **Choose the right compute** — Learn when Lambda is not enough, and when to use a container job (Fargate) or a big data framework (Glue)
2. **Ship a container** — Write a Dockerfile, build a Docker image, push it to ECR (AWS private image store), and run it once on Fargate
3. **Catalogue and query** — Convert CSV → Parquet, register it in the Glue Data Catalog, and write two SQL queries that answer the settlement reconciliation question

**Key details:**
- **1 stack (Labs 2–4)** — One SAM deployment for all of today
- **3 demos · 5 labs**
- Today's input is a checked-in fixture — 21 validated CSV files (606 tickets) + a BSP remittance file. One of these files is YOUR Day 4 output, byte-for-byte identical.

---

## Slide 2 - Day 4 → Day 5 Transition

**How today connects to yesterday:**

| Yesterday | Today |
|-----------|-------|
| Lambda wrote `validated/` as CSV rows (22 rows for Air Meridian, 25 Nov) | That exact file is in `day5/data/`, byte-for-byte — no need to redeploy Day 4 |
| Powertools Logger shaped to the contract | Today the same contract is emitted from a container, with plain `json.dumps()` to stdout — no library needed |
| Log retention was added in Lab 4 by redeploy | Today's log groups ship with `RetentionInDays` from the FIRST deploy — Day 4's lesson applied |

---

## Slide 3 - The Story So Far

**The pipeline story across all days:**

| Days | What happened |
|------|---------------|
| Days 1–4 | Air Meridian's ticket files land in S3, get validated and classified. `validated/` holds what passed. |
| Today | Convert to Parquet, register as tables, query with SQL. Finance gets two answers: who hasn't paid, and which remittances don't match? |

**What is "BSP remittance"?**
BSP = Billing and Settlement Plan — the IATA system where travel agencies pay airlines for tickets they sold. A remittance file is the payment record: "agency X paid Y for ticket Z." The reconciliation question is: does every due ticket have a matching payment?

**What is "reconciliation"?**
Matching two sets of records against each other. Here: matching the ticket records (what airlines issued) against the remittance file (what agencies paid). Anything that doesn't match is a discrepancy.

---

## Slide 4 - By 13:30 You Will Be Able To

| # | Task | Plain-English meaning |
|---|------|-----------------------|
| 01 | Pick the runtime | Choose Lambda, Fargate, or Glue using a decision table with numbers — not gut feeling |
| 02 | Write a Dockerfile | Pinned base image, cached dependencies, non-root user, nothing extra: 8/8 on the checker |
| 03 | Ship an image to ECR | Build for x86_64 from any laptop (including Apple Silicon Macs), or in CodeBuild without Docker. Immutable tags. |
| 04 | Run a task once | RunTask → STOPPED, read exit code and reason, logs CONFORMANT, 606 rows balanced |
| 05 | Catalogue the data | Register explicit Glue tables over Parquet files, load partitions, measure how filters save bytes |
| 06 | Reconcile settlement | Write the unmatched-remittance query and the reconciliation view: 2/2 on the answer key |

---

## Slide 5 - Agenda: 4 Hours

| Time | Activity | Coverage |
|------|----------|----------|
| 09:30 | Sync and set up | Push Day 4, pull main, day5 branch, pyarrow installed, 9/9 job tests, 0/8 Dockerfile |
| 09:45 | Part 1: Choose the runtime | Decision table, Lab 1 |
| 10:20 | Part 2: Container & ECR | Dockerfile, ECR, task definition, Demo 1, Lab 2 |
| 11:15 | Break | 15 minutes |
| 11:30 | Part 3: Run Once | RunTask lifecycle, container logging, Demo 2, Lab 3 |
| 12:15 | Part 4: Catalogue & Query | Glue catalog, Athena, reconciliation, Demo 3, Labs 4–5 |

---

## Slide 6 - Lab 0: Sync Setup

**Step 1 — Activate venv, push Day 4 work:**
```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
git add day4; git commit -m "m4: $L"; git push
```

**Step 2 — Pull latest main, create today's branch:**
```bash
git checkout main && git pull
git checkout -b day5-$L
```
**Expected:** `main` now has `day5/`.

**Step 3 — Install pyarrow:**
```bash
pip install -q -r requirements.txt
```
**Expected:** `pyarrow 21.0.0` — the SAME version the container image pins.

**What is pyarrow?**
Python library for reading and writing Parquet files. Like a CSV reader, but for Parquet format. Installed at the SAME version as inside the Docker image to prevent surprises.

**Step 4 — Open labs file:**
```bash
code day5/LABS.md
```

**Step 5 — The scoreboard:**
```bash
python3 day5/tests/run_tests.py
```
**Expected:** `job tests 9/9, Dockerfile 0/8` — the job code tests pass; you write the Dockerfile.

**Step 6 — Check if Docker is available:**
```bash
docker version --format '{{.Server.Version}}'
```
- **A version number:** Docker is running — build locally
- **An error:** Docker not available — use the cloud build (`build_in_cloud.py`)

---

## Slide 7 - Part 1 Intro: Choose the Runtime

**Part 1 covers:**
- When a batch job outgrows Lambda's limits
- A six-criteria decision table comparing Lambda, Fargate, and Glue
- Lab 1: apply the table to three real workloads

---

## Slide 8 - Concept 1: When a Batch Job Outgrows Lambda

**Today's job still FITS Lambda as a container image — but runs on Fargate because it's a standalone nightly job that grows.**

**Full comparison table:**

| Property | Lambda | Fargate Task | Glue (Spark) |
|----------|--------|-------------|--------------|
| **Max duration** | 15 minutes hard limit | No limit (default 8 h on v5.0+; 48 h on ≤4.0; < 7 days) | Hours, if needed |
| **Memory** | Up to 10,240 MB | Up to 120 GB, 16 vCPU | Scale out: DPUs × workers |
| **Package** | 250 MB unzipped · 10 GB image | Any image (ours: 107 MB) | Scripts + JARs on S3 |
| **Starts on** | An event, in milliseconds | RunTask, in ~30–60 seconds | A job run, in ~1 minute |
| **Bills** | Per millisecond of each invocation | Per second, 1-min minimum | DPU-hours, per second, 1-min minimum |
| **Best at** | Small, frequent, event-driven | One heavy job, run to completion | Big, distributed transforms |

**The five signals that a job needs a container:**

1. **Package size** — `pyarrow + boto3 ≈ 100 MB`. A ZIP file strains at this size; an image (Lambda image or Fargate) holds it easily.
2. **Runtime ceiling** — 15 minutes is a hard stop. A job that grows with the data will eventually hit it unexpectedly one night.
3. **Native dependencies** — Libraries with compiled C code (like pyarrow) are built for a specific OS and CPU. You must build the image for the CPU it will run on.
4. **Memory profile** — Processing a whole Parquet partition in memory at once. Size it from the manifest numbers, not by guessing.
5. **Long transforms** — Run to completion and exit with a code. No S3 event to answer, no retries to tune — it just runs until done.

---

## Slide 9 - Concept 2: The Selection Framework

**Three workloads, six criteria, one choice each:**

| Criterion | W1: file arrives | W2: nightly enrich | W3: 18-month rebuild |
|-----------|-----------------|--------------------|--------------------|
| Duration | < 5 seconds | 1–10 minutes | 1–2 hours |
| Data volume | ≤ 2,000 rows | ≤ 60,000 rows | 40 GB |
| Dependencies | stdlib + boto3 | pyarrow ~100 MB | Spark joins |
| Trigger shape | Per file, all day | Once a night | Quarterly |
| Cost shape | Per millisecond, idle-free | Per second | DPU-hours |
| Ops overhead | Lowest | An image to own | A Spark job to own |
| **Verdict** | **Lambda** | **Fargate** | **Glue** |

**Why each choice:**
- **W1 → Lambda:** Under 5 seconds, tiny dependencies, triggered by every file upload — idle-free per-ms billing is perfect
- **W2 → Fargate:** pyarrow is 100 MB (strains Lambda zip), runs once a night, could grow past 15 minutes — Fargate runs to completion, no hard limit
- **W3 → Glue:** 40 GB data, needs Spark for distributed joins, quarterly run — DPU-hours billing makes sense at this scale

**The five selection rules:**
1. **Start from the limit** — Does it fit 15 min and 10 GB with room to grow? If not, Lambda is out.
2. **Then the dependency** — Native heavy libraries push to an image. Spark-scale joins push to Glue.
3. **Then the trigger** — Per event: Lambda. Once, run to completion: Fargate. Big scheduled transform: Glue.
4. **Cost has a shape** — Idle-free per-ms vs per-second tasks vs DPU-hours. Match the billing model to the run pattern.
5. **Write the flip condition** — Name the number that would change your choice (e.g., "W2 would move to Lambda if it stayed under 10 min and 200 MB"). That's what a reviewer checks.

---

## Slide 10 - Lab 1: Your Mission (Choose the Runtime)

**Your mission:**
1. Copy `day5/design/m5-selection.template.md` to `m5-selection-<you>.md`
2. Fill all 18 cells (6 criteria × 3 workloads) with numbers or facts — not "good" or "bad"
3. Pick one runtime per workload and write the one-line reason a reviewer would accept
4. Write what would flip your W2 choice (e.g., "if duration grows past 15 min")

**Stretch:** W2 grows to 5 million rows a night. Does the choice change? At what number, and to what?

**Common mistakes:**
- "Fargate because containers are modern" — Not a reason. Which Lambda limit does W2 hit? Write the number.
- "Glue for everything with data" — Glue costs DPU-minutes and takes ~1 min to start. W1 runs thousands of times a day — that's very expensive.
- "Lambda can do W2 with a container image" — It can, up to 15 min and 10 GB. That IS a good flip condition — write it down.

---

## Slide 11 - Lab 1: Checkpoint Before Part 2

**You're ready if:**
- Every cell has a number or a fact
- W1 → Lambda, W2 → Fargate, W3 → Glue (or a different choice you can defend with numbers)
- One reason per workload a reviewer would accept
- A flip condition for W2
- Pushed: `m5 lab1: <you> selection`

---

## Slide 12 - Part 2 Intro: Container & ECR

**Part 2 covers:**
- Dockerfile anatomy — 5 decisions, in the order Docker caches them
- ECR, image tags, and CPU architecture — why you must build for `x86_64`
- Task definition — two roles, a size, and where logs go
- Demo 1: build, check, push
- Lab 2: your Dockerfile, your image in ECR

---

## Slide 13 - Concept 3: Dockerfile Anatomy

**What is a Dockerfile?**
A text file that describes how to build a Docker image — step by step. Like a recipe: start with this base, add these ingredients in this order. Docker builds it once, and the result (the image) runs identically everywhere.

**What is Docker?**
A tool for packaging an application and ALL its dependencies into a single portable unit called a container. When you run the container, it always has the same Python version, same libraries, same OS — regardless of what's installed on the host machine.

**Build context:** `day5/job/` — only `enrich.py`, `requirements.txt`, and `ref/` are included (via `.dockerignore`).

---

**The Dockerfile (shape — you write yours in Lab 2):**

```dockerfile
FROM public.ecr.aws/docker/library/python:3.12.x-slim
# pinned, slim, ECR Public

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# cached until requirements change

COPY enrich.py .
COPY ref/ ref/
# code last: it changes most

RUN useradd --uid 10001 --no-create-home appuser
USER appuser
# never root

ENTRYPOINT ["python", "enrich.py"]
# config arrives as env vars
```

**Line-by-line explanation:**

| Line | What it does | Why |
|------|-------------|-----|
| `FROM public.ecr.aws/.../python:3.12.x-slim` | Use an exact Python version from ECR Public | Pinned = never changes unexpectedly. `slim` = no extras (~50 MB vs ~1 GB for the full image). ECR Public has much looser pull rate limits than Docker Hub. |
| `WORKDIR /app` | Sets the working directory inside the container | All subsequent commands run from `/app` |
| `COPY requirements.txt .` | Copies only the requirements file first | Triggers `pip install` only when requirements change |
| `RUN pip install --no-cache-dir -r requirements.txt` | Installs all Python packages | `--no-cache-dir` keeps the image smaller |
| `COPY enrich.py .` and `COPY ref/ ref/` | Copy the actual application code LAST | Code changes more often than dependencies. This way a code change rebuilds in seconds (dependencies are cached). |
| `RUN useradd --uid 10001 --no-create-home appuser` | Creates a non-root user | Security: a bug in the job can't gain root access to the container |
| `USER appuser` | Switches to that user | From this point, all processes run as `appuser`, not root |
| `ENTRYPOINT ["python", "enrich.py"]` | The command that runs when the container starts | Config (bucket name, keys, etc.) comes from environment variables — nothing is hardcoded |

**Why ECR Public instead of Docker Hub?**
Docker Hub rate-limits anonymous pulls to ~100 per 6 hours per IP address. If your CI/CD system runs many builds from the same IP, it hits this limit. ECR Public allows 1 pull/second and 500 GB/month anonymously — far more generous.

---

## Slide 14 - Concept 4: ECR, Tags, and CPU Architecture

**What is ECR?**
Elastic Container Registry — AWS's private Docker image storage. Think of Docker Hub (a public image store) but private, inside your AWS account, and with security scanning.

**The ECR repository:** `accelya-m5-<id>-enrich` — private, scanned on push, tags immutable, last 5 images kept.

**The four commands to build and push:**

```bash
# 1. Build the image for Fargate's x86_64 CPU (works from any laptop)
docker build --platform linux/amd64 -t $REPO:v1 day5/job

# 2. Log Docker in to YOUR ECR registry (12-hour token)
aws ecr get-login-password | \
  docker login --username AWS --password-stdin $ECR

# 3. Tag with the full ECR image URL, then push
docker tag $REPO:v1 $IMG
docker push $IMG

# No Docker available? Use CodeBuild instead:
python3 day5/scripts/build_in_cloud.py $L
```

**The five concepts:**

1. **`--platform linux/amd64`** — Apple Silicon Macs (M1/M2/M3) run ARM architecture by default. Fargate runs on `x86_64` (Intel/AMD). If you build without `--platform`, the image is ARM and Fargate will show `exec format error` — the wrong binary format.
2. **Immutable tag `v1`** — `v1` always refers to one specific image. Trying to push a DIFFERENT image as `v1` fails. That's the point — if something changes, it must be `v2`. No silent overwrites.
3. **Login is a temporary token** — `get-login-password` returns a 12-hour token. Pipe it directly to `docker login` — never paste it into code or a file.
4. **Scan on push** — ECR automatically scans the image for known CVEs (security vulnerabilities in packages). Check the scan results before shipping to production.
5. **No Docker fallback** — `build_in_cloud.py` triggers the same `docker build --platform linux/amd64` command inside AWS CodeBuild (a managed build service).

**What is a CVE?**
Common Vulnerability and Exposure — a known security flaw in a software package. For example, an old version of OpenSSL might have a CVE that allows attackers to read encrypted data. ECR scan tells you which CVEs are in your image's packages.

---

## Slide 15 - Concept 5: Task Definition Anatomy

**What is a "task definition"?**
A blueprint for running a container on Fargate. Like a job description: what image to use, how much CPU/memory, what environment variables to set, and where logs go. The actual running container is called a "task."

**From `day5/template.yaml`:**

```yaml
RequiresCompatibilities: [FARGATE]
Cpu: '512'        # 0.5 vCPU
Memory: '1024'    # 1 GB RAM
RuntimePlatform: {CpuArchitecture: X86_64}
ExecutionRoleArn: …exec-role   # ECS uses this: pull image, create log stream
TaskRoleArn:      …task-role   # YOUR code uses this: read S3 validated/, write S3 curated/
ContainerDefinitions:
  - Name: enrich
    Image: …/accelya-m5-<id>-enrich:v1
    Environment:
      BUCKET, LEARNER_ID, INPUT_PREFIX, OUTPUT_PREFIX, LOG_LEVEL
    LogConfiguration:
      LogDriver: awslogs        # stdout → CloudWatch
      awslogs-group: /ecs/accelya-m5-<id>-enrich
```

**The five task definition concepts:**

1. **Execution role** — Used by ECS BEFORE your code runs: to pull the Docker image from ECR and create the CloudWatch log stream. Your code never sees this role.
2. **Task role** — Used BY your code: read `validated/*`, write `curated/ticket_issue/*` and its manifest. Nothing else. Least privilege.
3. **Sized from evidence** — 606 rows fit in 1 GB with room. The manifest tells you if the data grows and you need to increase this.
4. **`awslogs` driver** — Every `print()` or `json.dumps()` to stdout becomes a CloudWatch log event. The JSON lines go in as-is — the contract is maintained automatically.
5. **Retention 14 days** — Set in the template from the FIRST deploy. Day 4's lesson (never leave retention at "Never Expire") is built in from the start.

**Two roles explained simply:**

| Role | Used by | Allowed to |
|------|---------|-----------|
| Execution role (`exec-role`) | ECS service (not your code) | Pull Docker image from ECR; Create CloudWatch log stream |
| Task role (`task-role`) | Your `enrich.py` code | Read `validated/*` from S3; Write `curated/ticket_issue/*` and manifests to S3 |

---

## Slide 16 - Demo 1: Build, Check, Push

**What the instructor shows:**

**Step 1 — Checker on empty starter:**
```bash
python3 day5/scripts/check_dockerfile.py | tail -1
```
**Expected:** `0/8: no Dockerfile yet.` Each failure line says exactly what to fix.

**Step 2 — After writing Dockerfile:**
```bash
python3 day5/scripts/check_dockerfile.py | tail -1
```
**Expected:** `Dockerfile: 8/8 checks pass`

**Step 3 — Build for Fargate's CPU (ARM Mac):**
```bash
docker build --platform linux/amd64 -t $REPO:v1 day5/job
```
**Expected:** 28 seconds on an ARM Mac (emulated). Image is 107 MB.

**Step 4 — Check it starts:**
```bash
docker run --rm --platform linux/amd64 --entrypoint python \
  $REPO:v1 -c "import pyarrow, enrich; print('image ok')"
```
**Expected:** `image ok, pyarrow 21.0.0`

**Step 5 — Login and push:**
```bash
aws ecr get-login-password | docker login … $ECR
docker tag $REPO:v1 $IMG && docker push $IMG
```
**Expected:** `Login Succeeded · v1: digest: sha256:…`

**Step 6 — Verify what ECR holds:**
```bash
aws ecr describe-images --repository-name $REPO \
  --image-ids imageTag=v1 --query ...
```
**Expected:** tag `v1`, ~107 MB. Pushing again with the same tag: refused (immutable).

---

## Slide 17 - Lab 2: Your Mission (Dockerfile and Image)

**Your mission:**
1. Standard sandbox, proven with `sts`. Deploy the Day 5 stack (~2 min), then source `env.sh` again.
2. Prompt Part A: write `day5/job/Dockerfile`. Read it before you keep it. Checker: 8/8.
3. Docker: `build --platform linux/amd64`, check it starts, log in, tag, push.
4. No Docker: `python3 day5/scripts/build_in_cloud.py $L` does the same build in CodeBuild.
5. `describe-images` shows `v1`. Commit and push.

**Stretch:** Change one line of `enrich.py` and rebuild. Which layers come from cache? Then try to push it as `v1`.

---

## Slide 18 - Lab 2: Step-by-Step Playbook

**Step 1 — Account, env:**
```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text
source day5/scripts/env.sh <id>
```
**Expected:** Your sandbox account. `S`, `B`, `REPO`, `IMG` printed.

**Step 2 — Deploy the stack:**
```bash
(cd day5 && sam deploy --template-file template.yaml \
  --stack-name $S $F \
  --parameter-overrides LearnerId=$L GlueDatabase=$GDB)
source day5/scripts/env.sh <id>
```
**What `sam deploy` creates today:**
- S3 bucket (`accelya-m5-<you>`)
- ECR repository (`accelya-m5-<you>-enrich`) — private, immutable tags
- ECS Cluster
- Task Definition with two IAM roles (exec + task)
- CloudWatch Log Group (`/ecs/accelya-m5-<you>-enrich`, 14-day retention)
- Glue Database (`accelya_m5_<you>`)
- Athena Workgroup with 100 MB cut-off
- VPC Subnet + Security Group (needed for Fargate networking)

**Expected:** `Successfully created.` Then `source env.sh` again so `SUBNET` and `SG` variables are set.

**Step 3 — Write and check Dockerfile:**
```bash
# Ask AI assistant (Prompt Part A) → save to day5/job/Dockerfile
python3 day5/scripts/check_dockerfile.py
```
**Expected:** `Dockerfile: 8/8 checks pass`

**Step 4 — Build and check it starts:**
```bash
docker build --platform linux/amd64 -t $REPO:v1 day5/job
docker run --rm --platform linux/amd64 --entrypoint python $REPO:v1 -c ...
```
**Expected:** `image ok, pyarrow 21.0.0`

**Step 5 — Push (or cloud build):**
```bash
aws ecr get-login-password | docker login ... $ECR
docker tag $REPO:v1 $IMG && docker push $IMG
# No Docker: python3 day5/scripts/build_in_cloud.py $L
```
**Expected:** `digest: sha256:...` or `build SUCCEEDED, pushed ...:v1`

**Step 6 — Prove and commit:**
```bash
aws ecr describe-images --repository-name $REPO --image-ids imageTag=v1 ...
git add day5 && git commit -m "m5 lab2: $L image v1" && git push
```

---

## Slide 19 - Lab 2: Checkpoint Before the Break

**You're ready if:**
- Stack deployed; `env.sh` prints `SUBNET` and `SG`
- `check_dockerfile.py`: 8/8
- Image starts: `image ok, pyarrow 21.0.0` (or cloud build SUCCEEDED)
- `describe-images` shows tag `v1` in `accelya-m5-<you>-enrich`
- Pushed: `m5 lab2: <you> image v1`

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `toomanyrequests from Docker Hub` | `FROM` points at Docker Hub | Use `public.ecr.aws/docker/library/python:<x.y.z>-slim` |
| `tag invalid: … already exists` | Tag is immutable, can't overwrite `v1` | Build as `v2`, push as `v2`, redeploy with `ImageTag=v2` |
| `no basic auth credentials on push` | ECR login expired | Re-run the `get-login-password` line |
| `Cannot connect to the Docker daemon` | Docker isn't running | Start Docker Desktop, or use `build_in_cloud.py` |

---

## Slide 20 - Part 3 Intro: Run Once

**Part 3 covers:**
- The RunTask lifecycle — 5 stages from PROVISIONING to STOPPED, plus exit codes
- Logging contract from a container — same JSON, same `correlation_id`, no library needed
- Demo 2: two deliberate failures (missing config, wrong permissions)
- Lab 3: run the task, verify everything

---

## Slide 21 - Concept 6: RunTask Lifecycle and Exit Codes

**The 5 stages of a Fargate task:**

```
PROVISIONING → PENDING → RUNNING → DEPROVISIONING → STOPPED
   (ENI setup)  (image pull)  (~10 s work)  (cleanup)    (exit code)
```

- **PROVISIONING:** AWS sets up the network interface (ENI) in your subnet
- **PENDING:** ECS pulls the Docker image from ECR
- **RUNNING:** Your `enrich.py` code executes (~10 seconds for 606 rows)
- **DEPROVISIONING:** Network is detached, resources cleaned up
- **STOPPED:** Final state — has an exit code and a reason

**Rehearsal timing:** RunTask called at 16:58:33 → STOPPED at 16:59:38. About 65 seconds end-to-end; 34 seconds from start to stop.

**Exit codes and what they mean:**

| Code | Meaning | Action |
|------|---------|--------|
| **0** | Success — `curated/` written, balanced | Done |
| **2** | Config missing (`ConfigError`) | Fix the task definition; don't retry |
| **3** | No input under `INPUT_PREFIX` | Check the upstream job (did `validated/` get populated?) |
| **4** | rows in ≠ rows out (unbalanced) | A bug — stop and investigate |
| **1** | Anything else (AWS error) | Read `error_type` + `error_code` first |

**The five task lifecycle rules:**

1. **One run = one RunTask** — `--overrides` sets `CORRELATION_ID` for THIS run only. The task definition stays the same.
2. **Wait, don't poll** — `aws ecs wait tasks-stopped` blocks until the task reaches STOPPED — no manual polling loop needed.
3. **Read three fields** — `lastStatus`, `exitCode`, `stoppedReason`. The message "Essential container exited" is NORMAL — it just means your code finished.
4. **Exit codes mean actions** — Codes 2 and 4 are never retried. Code 1 might be — read `error_code` first.
5. **`CannotPullContainerError`** — This appears in `stoppedReason` when ECS can't pull the image or can't connect to the network. Your code never ran — it's an infrastructure issue.

**What is ENI?**
Elastic Network Interface — a virtual network card that Fargate attaches to your container so it can communicate on your VPC (Virtual Private Cloud) network, reach ECR to pull the image, and reach S3.

---

## Slide 22 - Concept 7: Logging Contract from a Container

**Key insight:** The contract from Day 2 doesn't require Powertools or any special library. The container just prints one JSON object per line to stdout. The `awslogs` driver ships each line to CloudWatch. `check_logs.py` can't tell the difference.

**What the logs look like (CloudWatch, `/ecs/accelya-m5-<id>-enrich`):**

```json
{"ts":"…Z","level":"INFO","service":"accelya-m5-jr6-enrich",
 "correlation_id":"jr6-d5-001",
 "boundary":"s3(validated)->ecs(enrich)",
 "message":"job.started","learner_id":"jr6"}

... 21 × file.read   (key, bytes — one per input file)
...  7 × partition.written   (key, bytes — one per Parquet partition)

{"message":"job.finished","record_count":606,"duration_ms":…}

# On failure — the error type and AWS code, nothing else:
{"level":"ERROR","message":"job.failed",
 "error_type":"ClientError","error_code":"AccessDenied"}
```

**The five container logging rules:**

1. **`correlation_id` from the run** — Set as `CORRELATION_ID` env var in the `--overrides` of each `RunTask` call. If missing, the job mints `m5-…` and logs a `WARNING`.
2. **One task, one stream** — `task_logs.py` reads the CloudWatch log stream for one specific task ID: 30 lines, all with this run's correlation ID.
3. **Failures are lines too** — `error_type` + `error_code` for AWS errors. No traceback, no exception message.
4. **Exit code, not a re-raise** — Unlike Day 4's Lambda, the container exits cleanly with a code. The Lambda runtime logs the traceback itself; here, nothing else prints — the full stream stays CONFORMANT.
5. **Counts, never values** — Key names and byte counts only. Not a PNR, not a fare amount. The test greps for a PNR — it must not appear.

---

## Slide 23 - Demo 2: Two Failures on Purpose

**What the instructor shows:**

**Step 1 — The happy run (rehearsal `jr6`):**
```bash
aws ecs run-task ... --overrides '…CORRELATION_ID…jr6-d5-001…'
```
**Expected:** `STOPPED · exit 0 · 30 lines · CONFORMANT`

**Step 2 — Run 2: BUCKET overridden to empty:**
```json
{"containerOverrides":[{"name":"enrich","environment":[
  {"name":"CORRELATION_ID","value":"<you>-d5-002"},
  {"name":"BUCKET","value":""}
]}]}
```
**Expected:** Simulates "someone set up a new environment and forgot the bucket name."

**Step 3 — Run 3: Input prefix set to `curated/` (wrong):**
```json
{"name":"INPUT_PREFIX","value":"curated/"}
```
The task role only allows listing `validated/*` — reading `curated/` will be denied.

**Step 4 — Compare both stopped tasks:**
```bash
aws ecs describe-tasks --cluster $CL --tasks $T2 $T3 \
  --query 'tasks[].{exit:containers[0].exitCode,…}' --output table
```
**Expected:** `d5-002 → exit 2 · d5-003 → exit 1`

**Step 5 — All three runs conformant:**
```bash
for T in $T1 $T2 $T3; do
  python3 day5/scripts/task_logs.py $T | python3 day2/scripts/check_logs.py - | tail -1
done
```
**Expected:** `CONFORMANT ×3` — even the failure runs produce clean logs.

**Step 6 — Read the two ERROR lines:**
```bash
python3 day5/scripts/task_logs.py $T2 | grep ERROR
python3 day5/scripts/task_logs.py $T3 | grep ERROR
```
**Expected:** `ConfigError/BUCKET` and `ClientError/AccessDenied` — class name and AWS code only, no traceback.

---

## Slide 24 - Lab 3: Run the Task Once, Prove It

**Your mission:**
1. Land the checked-in fixture: `aws s3 sync day5/data/validated → s3://$B/validated/` (21 files)
2. `run-task` with `CORRELATION_ID=<you>-d5-001`, wait for STOPPED, read exit code and reason
3. Logs of THIS task (`task_logs.py`): `check_logs.py` CONFORMANT, all 30 lines carry your ID
4. Output: 7 Parquet partitions, manifest `606 = 606, balanced`

**Stretch:** Run it again with `d5-005`. Compare the Parquet ETags with the first run. Why are they the same? (Same input + same code = same output bytes)

---

## Slide 25 - Lab 3: Step-by-Step Playbook

**Step 1 — Land the input (21 files from `day5/data/validated/`):**
```bash
aws s3 sync day5/data/validated s3://$B/validated/ --quiet
aws s3 ls s3://$B/validated/ --recursive | wc -l
```
**Expected:** `21` — these are the validated CSV files from multiple days and airlines.

**What is `aws s3 sync`?**
Copies all files from a local folder to S3, skipping files that already exist with the same content. Like a one-way file sync — only uploads what's new or changed.

**Step 2 — Run the task:**
```bash
TASK=$(aws ecs run-task \
  --cluster $CL --task-definition $TD \
  --launch-type FARGATE \
  --network-configuration "…$SUBNET…$SG…" \
  --overrides '…CORRELATION_ID…'$L'-d5-001…' \
  --query 'tasks[0].taskArn' --output text)
```
**Expected:** A task ARN (a long unique identifier for this specific run). Copy the full command from `LABS.md`.

**Step 3 — Wait, then read the result:**
```bash
aws ecs wait tasks-stopped --cluster $CL --tasks $TASK
aws ecs describe-tasks --cluster $CL --tasks $TASK --query ...
```
**Expected:** `STOPPED, exit 0, 'Essential container in task exited'`

**Step 4 — Check logs of THIS task:**
```bash
python3 day5/scripts/task_logs.py $TASK | python3 day2/scripts/check_logs.py
python3 day5/scripts/task_logs.py $TASK | grep -c "$L-d5-001"
```
**Expected:** `CONFORMANT (30 lines)`. Count of your ID: `30`.

**Step 5 — List the Parquet files:**
```bash
aws s3 ls s3://$B/curated/ticket_issue/ --recursive | awk '{print $4}'
```
**Expected:** 7 files, one per partition: `settlement_date=…/airline_code=…/part-00000.parquet`

**Step 6 — Read the manifest:**
```bash
aws s3 cp s3://$B/manifests/curated/ticket_issue.manifest.json - | python3 -c ...
```
**Expected:** `606  606  balanced True  7 partitions`

---

## Slide 26 - Lab 3: Checkpoint Before Part 4

**You're ready if:**
- 21 files in `validated/`
- Task STOPPED with exit 0 and "Essential container in task exited"
- `task_logs.py | check_logs.py`: CONFORMANT; all 30 lines carry `<you>-d5-001`
- 7 partitions under `curated/ticket_issue/`
- Manifest: 606 in, 606 out, balanced

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `CannotPullContainerError` | No `v1` image in ECR, or no network route out | Check `describe-images` and that `SUBNET`/`SG` are set |
| `subnets=[] / InvalidParameterException` | `SUBNET` variable is empty | Re-run `source day5/scripts/env.sh <id>` after deploy |
| `exit 3, input.empty` | Sync didn't run or went to wrong bucket | Check `aws s3 ls s3://$B/validated/` |
| `Waiter TasksStopped failed: Max attempts` | Task ran over 10 minutes | `describe-tasks`, then read the log |

---

## Slide 27 - Part 4 Intro: Catalogue & Query

**Part 4 covers:**
- Glue Data Catalog — registering Parquet files as a queryable table
- Athena and partition pruning — paying for only what you read
- Settlement reconciliation — the two SQL queries finance needs
- Demo 3, Labs 4–5

---

## Slide 28 - Concept 8: The Glue Data Catalog

**What is the Glue Data Catalog?**
A metadata store that describes your S3 files as if they were database tables. The actual data stays in S3 — the catalog just stores the schema (column names and types), the location, and the list of partitions. Athena uses the catalog to know HOW to read the files.

**Real-world analogy:** The catalog is like a library index card: it doesn't contain the book, but it tells you where the book is, what language it's in, and how it's organized.

**The SQL to create the table (`day5/sql/01_create_curated.sql`):**

```sql
CREATE EXTERNAL TABLE IF NOT EXISTS ticket_issue (
  pnr          string,
  ticket_number string,
  airline_name  string,
  fare_class    string,
  origin        string,
  destination   string,
  issue_date    date,
  fare_amount   decimal(12,2),   -- money: NEVER double
  currency      string,
  agency_iata   string,
  flags         string,
  business_date date,
  source_key    string,
  source_line   int)
PARTITIONED BY (settlement_date date, airline_code string)
STORED AS PARQUET
LOCATION 's3://${BUCKET}/curated/ticket_issue/'

-- Step 02: load the partitions
-- MSCK REPAIR TABLE ticket_issue   (finds 7 partitions)
```

**Key points explained:**

| Term | Explanation |
|------|-------------|
| `EXTERNAL TABLE` | The data lives in S3; Glue just points to it. Dropping the table doesn't delete the files. |
| `decimal(12,2)` | Exact money type — never `double` or `float`. A crawler might guess `double`, which causes rounding errors. |
| `PARTITIONED BY` | The folder structure on S3 — `settlement_date=…/airline_code=…/`. Athena can skip entire folders based on these. |
| `STORED AS PARQUET` | Tells Athena the file format |
| `LOCATION` | The S3 path where the Parquet files live — the same `curated/ticket_issue/` the Fargate job wrote |
| `MSCK REPAIR TABLE` | Scans S3 and registers all the partition folders it finds. Run this after new data is added. |

**The five catalog rules:**

1. **Database name** — `accelya_m5_<id>`, from the template. Glue names can't have hyphens — `env.sh` converts the learner ID.
2. **Explicit DDL** — You decide types and partitions. Reviewable in git; same result every time.
3. **Crawler vs explicit** — A Glue Crawler infers the schema automatically — handy for unknown data, but it CAN guess `fare_amount` as `double`. Use explicit DDL for financial data.
4. **Partitions are folders** — `settlement_date=2026-11-24/airline_code=AI/` in S3. `MSCK REPAIR` registers them.
5. **Partition projection** — An advanced feature that skips the repair step entirely for large catalogs. Not needed for 7 partitions.

---

## Slide 29 - Concept 9: Athena, Parquet, and Pruning

**What is Athena?**
Amazon Athena is a serverless SQL query service that runs queries directly against files in S3. No database to manage, no servers to provision. You pay per TB of data scanned (currently $5/TB, with a 10 MB minimum per query).

**Two ways Athena reads less data (and costs less):**

**Method 1 — Partition pruning (folder level):**
```sql
-- Query 05 (pruned): uses partition columns
WHERE settlement_date = DATE '2026-11-24'
  AND airline_code = 'AI'
```
Athena skips entire S3 folders that don't match. Never opens files in other partition folders.

**Method 2 — Parquet column statistics (file level):**
```sql
-- Query 04 (no pruning): uses non-partition columns
WHERE issue_date = DATE '2026-11-24'
  AND airline_name = 'Air Meridian'
```
Parquet stores min/max statistics per column. If the min date in a file is `2026-11-25`, Athena skips that file without reading it.

**Rehearsal measurements on this fixture:**

| Query | Filter type | Bytes scanned |
|-------|------------|---------------|
| `04_no_pruning.sql` | `issue_date + airline_name` (column filter) | 1,470 bytes |
| `05_pruned.sql` | `settlement_date + airline_code` (partition filter) | 1,288 bytes |

**Result:** Same answer — `179 AI tickets, ₹8,836,958.12`.

**Why so close?** Each Parquet file holds one airline and one week. Parquet's min/max statistics let it skip the irrelevant files even without partition pruning. At 18 months of history with mixed files, the partition filter would save much more.

**Cost note:** Both queries cost the 10 MB minimum today (the actual files are tiny). At scale, the difference matters significantly.

**The five Athena rules:**
1. **Partition by the filter** — Finance asks by settlement date and airline code — that's the folder layout
2. **Columnar format** — Parquet reads only the columns a query needs, and uses min/max statistics to skip data
3. **Workgroup guard** — 100 MB cut-off: Athena cancels the query at the limit and charges only for what it scanned
4. **Results expire** — `athena-results/` has a 7-day lifecycle rule in the template (auto-deleted)
5. **Measure, don't assume** — The two filters agree here because `settlement_date` is derived from `issue_date` by a weekly rule. Not a general equivalence.

---

## Slide 30 - Concept 10: Settlement Reconciliation

**The question:** Which tickets were due but not remitted, and which remittances don't match a ticket?

**How it works:** A `FULL OUTER JOIN` between the ticket table (606 rows from `curated/`) and the remittance file (BSP file, uploaded to S3) on `ticket_number`.

**What is a FULL OUTER JOIN?**
A SQL join that returns ALL rows from BOTH tables — even if there's no match. Left table only → ticket with no remittance. Right table only → remittance with no ticket. Both match → matched.

**The CASE logic (applied in this order):**

| Status | Condition | Count |
|--------|-----------|-------|
| `UNKNOWN_TICKET` | Remittance received, but no such ticket in our records | 2 |
| `AMOUNT_MISMATCH` | Remittance received, but the amount ≠ fare amount | 3 |
| `MATCHED` | Remittance received, correct amount (early payment also = MATCHED) | 351 |
| `NOT_DUE` | No remittance; settlement date is AFTER the lab cut-off (27 Nov) | 247 |
| `MISSING_REMITTANCE` | No remittance; settlement date is ON OR BEFORE the lab cut-off | 5 |

**The numbers:**
```
608 total rows = 606 tickets + 2 remittance-only (UNKNOWN_TICKET)
Unmatched remittances = 2 UNKNOWN_TICKET + 3 AMOUNT_MISMATCH = 5 rows
Total shortfall = ₹750.50
```

**Lab cut-off** = `max(remittance_date)` from the BSP file = 27 Nov 2026. Tickets due on or before this date with no payment = `MISSING_REMITTANCE`.

**The five reconciliation rules:**
1. **Remittance first** — Anything remitted is UNKNOWN, MISMATCH, or MATCHED. Paid before due? Still MATCHED.
2. **Then due or not** — Nothing remitted: NOT_DUE if after the lab cut-off, MISSING if on or before.
3. **One row per ticket** — 608 holds only if `ticket_number` is unique on each side. `check_recon` tests this.
4. **Decimal on both sides** — `decimal(12,2) = decimal(12,2)`. No `double`, no `round()`. ₹0.50 short is a real finding.
5. **The late ticket** — Issued 30 Sep, flagged "late" by Day 3's rule, settlement due 9 Oct: status = `MISSING_REMITTANCE`. The flag from Day 3 mattered.

---

## Slide 31 - Demo 3: Register, Prune, Reconcile

**What the instructor shows:**

**Step 1 — Upload remittance, register tables:**
```bash
aws s3 cp day5/data/remittance/bsp_remittance_2026-11-27.csv s3://$B/remittance/
python3 day5/scripts/athena.py day5/sql/01_create_curated.sql  # then 02, 03
```
**Expected:** `SUCCEEDED ×3` — two tables created, partitions loaded.

**Step 2 — Show partitions:**
```bash
python3 day5/scripts/athena.py -e "SHOW PARTITIONS ticket_issue"
```
**Expected:** 7 partitions: 3 settlement dates × airlines.

**Step 3 — Same result, two filters:**
```bash
python3 day5/scripts/athena.py day5/sql/04_no_pruning.sql
python3 day5/scripts/athena.py day5/sql/05_pruned.sql
```
**Expected:** `179 · ₹8,836,958.12` on this fixture · 1,470 vs 1,288 bytes.

**Step 4 — Stubs honestly scored:**
```bash
python3 day5/scripts/check_recon.py
```
**Expected:** `0/2: wrong columns, view missing`

**Step 5 — Trainer copies solution files:**
```bash
cp trainer-only/solutions/day5/1[01]_*.sql day5/sql/
python3 day5/scripts/athena.py day5/sql/10_unmatched_remittance.sql
```
**Expected:** 5 rows: 2 UNKNOWN_TICKET, 3 AMOUNT_MISMATCH.

**Step 6 — View and key:**
```bash
python3 day5/scripts/check_recon.py
python3 day5/scripts/athena.py day5/sql/12_recon_summary.sql
```
**Expected:** `2/2 · 608 rows · 351 · 3 · 5 · 247 · 2`

---

## Slide 32 - Lab 4: Catalogue, Query, Reconcile

**Your mission:**
1. Land the remittance file; run SQL scripts 01, 02, 03 with `athena.py`; `SHOW PARTITIONS`: 7
2. Run queries 04 and 05: the same result, two filters. Write both scanned-bytes numbers and explain why they're close.
3. Prompt Part B: write `10_unmatched_remittance.sql` and `11_settlement_recon.sql`. Read the SQL before running it.
4. `check_recon.py` until 2/2, then `12_recon_summary.sql`.

**Stretch:** Add a column `days_overdue` to the view for `MISSING_REMITTANCE` rows. Does `check_recon` still pass?

---

## Slide 33 - Lab 4: Step-by-Step Playbook

**Step 1 — Upload remittance and create tables:**
```bash
aws s3 cp day5/data/remittance/bsp_remittance_2026-11-27.csv s3://$B/remittance/
python3 day5/scripts/athena.py day5/sql/01_create_curated.sql  # then 02, 03
```
**Expected:** `SUCCEEDED rows=0 scanned=0 bytes` (×3) — DDL queries read no data.

**Step 2 — Show partitions:**
```bash
python3 day5/scripts/athena.py -e "SHOW PARTITIONS ticket_issue"
```
**Expected:** 7 lines, `SUCCEEDED rows=7`

**Step 3 — Column filter vs partition filter:**
```bash
python3 day5/scripts/athena.py day5/sql/04_no_pruning.sql
python3 day5/scripts/athena.py day5/sql/05_pruned.sql
```
**Expected:** `179 · 8836958.12` both · 1,470 vs 1,288 bytes.

**Step 4 — Write and run your two queries:**
```bash
# Prompt Part B → day5/sql/10_...sql and 11_...sql
python3 day5/scripts/athena.py day5/sql/10_unmatched_remittance.sql
```
**Expected:** 5 rows, ordered by `ticket_number`.

**Step 5 — Check against the key:**
```bash
python3 day5/scripts/check_recon.py
```
**Expected:** `608 rows, one per ticket · 2/2 checks pass`

**Step 6 — Summary and commit:**
```bash
python3 day5/scripts/athena.py day5/sql/12_recon_summary.sql
git add day5 && git commit -m "m5 lab4: $L recon 2/2" && git push
```
**Expected:** `AMOUNT_MISMATCH 3 · MATCHED 351 · …` Pushed.

---

## Slide 34 - Lab 4: Checkpoint Before Lab 5

**You're ready if:**
- Two tables in `accelya_m5_<you>`; `SHOW PARTITIONS` lists 7
- Queries 04 vs 05: same result; ~1,470 vs ~1,288 bytes, and you can say why they're close
- `10_unmatched_remittance`: 5 rows, matching the key
- `settlement_recon`: 608 rows (606 + 2), `351 · 3 · 5 · 247 · 2`
- Pushed: `m5 lab4: <you> recon 2/2`

**Common problems:**

| Problem | Cause | Fix |
|---------|-------|-----|
| `COLUMN_NOT_FOUND … fare_amount` | View still has the stub SELECT | Run `check_recon` after replacing query 11's SELECT |
| `0 rows from ticket_issue` | Partitions not loaded | Re-run `02_load_partitions.sql` (MSCK REPAIR) |
| `608 rows but counts differ` | CASE order wrong | Remittance checks first (UNKNOWN → MISMATCH → MATCHED), then NOT_DUE vs cut-off |
| `AMOUNT_MISMATCH 2` (should be 3) | Cast to `double` or `round()` hid the ₹0.50 difference | Compare `decimal(12,2)` values directly — no casting |

---

## Slide 35 - Lab 5: Review and Clean Up

**Your mission:**
1. Copy `day5/reviews/m5-review.template.md` to `m5-review-<you>.md`
2. Review a neighbour's branch: selection table, Dockerfile, run evidence, Parquet data, SQL queries. Score 1–5 with evidence.
3. Logging-contract conformance is a mandatory review line. One verdict, one most-important fix.
4. `bash day5/scripts/cleanup_day5.sh $L`: left-overs check prints nothing. Push.

**What cleanup deletes:** Stops any running task, empties the S3 bucket, deletes the CloudFormation stack — which removes: ECR images, Glue database and tables, Athena workgroup, ECS cluster, and VPC resources.

---

## Slide 36 - Review: Anti-Patterns

**Five things the review checklist catches from today:**

---

**Anti-pattern 01 — `FROM python:latest`**

| What happened | What to do instead |
|---------------|--------------------|
| Unpinned, full base image from Docker Hub | `public.ecr.aws/.../python:<x.y.z>-slim`: pinned version, slim variant, ECR Public for better rate limits |

---

**Anti-pattern 02 — Built on a Mac, run on x86**

| What happened | What to do instead |
|---------------|--------------------|
| `docker build` without `--platform` on Apple Silicon → ARM image → `exec format error` on Fargate | Always `--platform linux/amd64`, or set `RuntimePlatform: ARM64` in the task definition if you want to run ARM |

---

**Anti-pattern 03 — One role for everything**

| What happened | What to do instead |
|---------------|--------------------|
| Task role also pulls images; or execution role reads S3 | Execution role: ECS infrastructure only. Task role: your code's S3 access only. Least privilege always. |

---

**Anti-pattern 04 — Money as double**

| What happened | What to do instead |
|---------------|--------------------|
| Glue Crawler guessed `fare_amount` as `double`; `round()` in the join hid a ₹0.50 mismatch | `decimal(12,2)` in explicit DDL; compare decimals directly — no casting, no rounding |

---

**Anti-pattern 05 — A hardcoded date in the view**

| What happened | What to do instead |
|---------------|--------------------|
| `WHERE settlement_date <= DATE '2026-11-27'` hardcoded | Cut-off from `max(remittance_date)`: when next cycle runs, the view still works |

---

## Slide 37 - Review: Before You Leave the Room

**Final checklist:**
- Lab 1: selection table and reasons pushed
- Lab 2: Dockerfile 8/8, image v1 in ECR
- Lab 3: exit 0, CONFORMANT, 606 balanced
- Lab 4: `check_recon` 2/2, both scan numbers
- Lab 5: review pushed, cleanup clean, sandbox ended

```bash
python3 day5/tests/run_tests.py | tail -1
# Expected: Day 5: job tests 9/9, Dockerfile: 8/8 checks pass

bash day5/scripts/cleanup_day5.sh $L
# Expected: Left-overs check (should print nothing): Done.

git status   # nothing unpushed
```

---

## Slide 38 - Day 5 → Day 6

**Next: From nightly batch to events as they happen (Module 6, Monday)**

| What | What it means |
|------|---------------|
| **WE QUEUE** | Standard vs FIFO SQS queues: visibility timeout, at-least-once delivery, `MessageGroupId` on the PNR |
| **WE FAIL ON PURPOSE** | DLQ and redrive: `maxReceiveCount`, inspect the failed message, fix it, redrive back to the source queue |
| **WE KEEP THE THREAD** | `correlation_id` in SQS message ATTRIBUTES (not in the body): reaches the logs without parsing the payload |

**Day 6 input:** A fresh stack and a generator script for booking and cancellation events. Nothing from today needs to survive the weekend.

**What is FIFO queue?**
First-In-First-Out — messages are processed strictly in order. Regular SQS queues are "best effort" ordering. FIFO guarantees order AND exactly-once delivery within a 5-minute window. Used when order matters (e.g., booking before cancellation for the same PNR).

**What is `maxReceiveCount`?**
The number of times SQS allows a consumer to try processing a message before giving up and sending it to the DLQ. Example: `maxReceiveCount=3` means 3 failed attempts → message goes to DLQ.

---

## Slide 39 - Day 5: Wrapped

**Summary of what you accomplished today:**

**You Chose:**
- Lambda, Fargate, or Glue from the numbers in a decision table — and wrote what would flip the choice

**You Shipped:**
- A pinned, non-root Docker image to ECR, built for `x86_64`
- Ran it once on Fargate with named exit codes and contract-conformant logs

**You Answered:**
- Who hasn't paid and what doesn't match: 2/2 on the answer key
- 608 reconciliation rows, ₹750.50 short, ready for Module 10's capstone

**Core principle of Day 5:**
_"One container. One answer."_
- Right compute for the job (Lambda vs Fargate vs Glue)
- One immutable image, one task run, one balanced manifest
- One clear SQL answer finance can rely on

**Next:** Day 6 — Event-Driven Architecture on AWS · Mon 30 Nov 09:30

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Fargate** | AWS serverless container runner — you provide the Docker image; AWS handles the servers |
| **ECS** | Elastic Container Service — AWS's service for running containers |
| **Task** | A single running instance of a task definition on Fargate |
| **Task definition** | Blueprint for a Fargate task: image, CPU, memory, roles, env vars, logging |
| **RunTask** | AWS CLI/API call that starts a Fargate task |
| **Execution role** | IAM role used by ECS before your code runs: pull image, create log stream |
| **Task role** | IAM role used by your application code inside the container |
| **Docker** | Tool for packaging an app + all its dependencies into a portable container |
| **Dockerfile** | Text file that defines how to build a Docker image, step by step |
| **Docker image** | The built, immutable package containing your app and its dependencies |
| **Container** | A running instance of a Docker image |
| **ECR** | Elastic Container Registry — AWS private Docker image storage |
| **Immutable tag** | An image tag (like `v1`) that cannot be overwritten — prevents silent changes |
| **`--platform linux/amd64`** | Build flag ensuring the image is built for x86_64 (Intel/AMD) CPU |
| **ARM / Apple Silicon** | Modern Macs use ARM CPUs (M1/M2/M3); Fargate defaults to x86_64 |
| **`exec format error`** | Error when you run an ARM image on an x86 machine (or vice versa) |
| **ENI** | Elastic Network Interface — virtual network card attached to a Fargate task |
| **CVE** | Common Vulnerability and Exposure — a known security flaw in a software package |
| **pyarrow** | Python library for reading/writing Parquet files |
| **Parquet** | Compressed, column-oriented file format — efficient for analytics queries |
| **Columnar format** | Stores data by column instead of by row — faster for queries that only need a few columns |
| **Partition pruning** | Skipping entire S3 folders based on query filters — reads less data |
| **Partition** | A sub-folder in S3 that groups data by a column value (e.g., `settlement_date=2026-11-24/`) |
| **Glue Data Catalog** | AWS metadata store that describes S3 files as database tables |
| **Glue Crawler** | Tool that infers schema from files automatically — can guess wrong for money fields |
| **External table** | A Glue/Athena table where data stays in S3; dropping the table doesn't delete files |
| **MSCK REPAIR TABLE** | SQL command to scan S3 and register all partition folders in the Glue catalog |
| **DDL** | Data Definition Language — SQL statements that define table structure (`CREATE TABLE`) |
| **Athena** | AWS serverless SQL query service — queries files directly in S3, no database server |
| **Workgroup** | Athena setting that can limit max bytes scanned per query |
| **`decimal(12,2)`** | Exact decimal type for money — 12 digits total, 2 after the decimal point |
| **BSP remittance** | Billing and Settlement Plan — IATA system where agencies pay airlines; the remittance file is the payment record |
| **Reconciliation** | Matching two sets of records to find discrepancies |
| **FULL OUTER JOIN** | SQL join returning all rows from both tables — even when there's no match on either side |
| **`MATCHED`** | Remittance received with correct amount |
| **`AMOUNT_MISMATCH`** | Remittance received but amount is wrong |
| **`UNKNOWN_TICKET`** | Remittance received for a ticket not in our records |
| **`MISSING_REMITTANCE`** | Ticket due for payment but no remittance received |
| **`NOT_DUE`** | Ticket not yet due for settlement at the time of reconciliation |
| **`awslogs` driver** | Docker log driver that ships stdout lines to CloudWatch automatically |
| **Exit code** | An integer a program returns when it finishes: 0 = success; non-zero = failure |
| **`aws ecs wait tasks-stopped`** | CLI command that blocks until a Fargate task finishes |
| **`stoppedReason`** | Text explanation of why a Fargate task stopped |
| **CodeBuild** | AWS managed build service — runs `docker build` in the cloud when local Docker isn't available |
| **SQS** | Simple Queue Service — AWS message queue (covered Day 6) |
| **FIFO queue** | SQS queue that guarantees message order and exactly-once delivery |
| **`maxReceiveCount`** | How many times SQS tries a message before sending it to the DLQ |
| **`MessageGroupId`** | FIFO queue field that groups related messages — all messages with the same PNR are processed in order |
