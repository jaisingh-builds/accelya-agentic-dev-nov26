# DAY 9 - Module 9: Agentic Development Using AWS
### Topic: Run It Like Someone Else Is On Call
**Date:** Thu 3 Dec, 09:30–13:30

---

## Slide 1 - Title / Cover Page

**What Day 9 is about:**

From Day 4 to Day 8, you built five different components — a file validator, an enrichment job, an events pipeline, a refund decider, and an AI model. Today you don't build anything new. Instead, you treat everything you built as one working system and ask: **"If something breaks at 3am and I'm not here, can someone else figure it out?"**

That means three things:

1. **Watch** — Set up a single screen (dashboard) that shows what every component is doing, and alarms that ring only when something actually needs a human.
2. **Debug** — The trainer will secretly break one thing in your system. Using only logs and metrics — no hints — you must figure out what broke and where before anyone tells you.
3. **Lock and Cost** — Make sure every part of the system only has the permissions it needs (not more), and check every AWS service to see what's costing money and why.

**What is an "estate"?**
Like how a company might own multiple buildings — your "AWS estate" is all the stacks, Lambda functions, queues, and storage buckets you built from Days 4–8. Today you manage them as one unit.

---

## Slide 2 - Days 4–8 → Day 9

**The five things you built over the past five days:**

- **Day 4 (Batch):** Airline ticket files arrive in S3, a Lambda function validates them and sorts them into folders (zones). Failed files go to a DLQ (a "failed items bin").
- **Day 5 (Container):** A Docker container job reads those validated files, converts them to Parquet format, and writes a reconciliation report. When done, it exits with a number (exit code) that tells you if it succeeded or failed.
- **Days 6–8 (Real time):** Cancellation events come in through an API, flow through an SQS queue, get processed by a Lambda "decider", and a SageMaker AI model assigns a risk score to decide if the refund is approved or needs manual review.

**Today's starting point:** Instead of using YOUR own work from Days 4–8 (which might have bugs), `deploy_estate.sh` deploys the trainer's reviewed, working versions of all three in parallel. Your branches stay as they are.

---

## Slide 3 - What's New Today

**Three new things the estate needs before you can hand it over:**

**WATCH — Can you see what's happening?**
- Build one CloudWatch dashboard: a single screen showing batch, container, and real-time all together, left to right in the order data flows.
- Set up 7 alarms. Each threshold number must come from a real fact (like "the SQS timeout is 300 seconds"), not from guessing.
- One "ops inbox" (an SQS queue): every alarm notification AND every container failure lands here. One place to look.

**DEBUG — Can you find problems without asking anyone?**
- The trainer secretly breaks one thing using `incident.py inject`. You get a code, not a description.
- Using only metrics and logs, you must name the exact "boundary" that broke (e.g., "decider → SageMaker") and write your evidence BEFORE the trainer reveals the answer.

**LOCK AND COST — Is it secure and affordable?**
- A script (`iam_review.py`) shows every IAM role, what permissions it has, and flags anything too broad.
- Day 4's processor has a problem: its role uses an AWS pre-made policy that gives it access to ALL log groups in the account. You'll fix it to allow access only to its own log group.
- `cost_check.py` shows what each service costs. You decide: keep the setting or change it, and write why.

**Why the Day 2 logging contract matters today:**
Every log line your code writes has a `correlation_id` (a unique ID per request), a `level` (INFO/WARNING/ERROR), and a `message`. Because every component uses the same format, one query can search across all three systems at once and trace one request from start to finish.

---

## Slide 4 - By 13:30 You Will Be Able To

Six things you'll walk away having done:

1. **Deploy an estate** — Three stacks deployed in parallel in about 13 minutes total (not 39 minutes one-by-one)
2. **Set thresholds on evidence** — Seven alarms, each number justified by a real measurement
3. **Dashboards and alarms as code** — Written in a SAM template: 6 dashboard views, 4 alarms, one SNS topic for alerts
4. **Find a fault from telemetry** — Name the broken boundary and show two readings that prove it, before the reveal
5. **Review IAM, fix one finding** — Read every role's permissions, replace one over-broad policy with a tighter one
6. **Decide every cost setting** — Go through each AWS service, check its cost setting, keep or change with a reason

---

## Slide 5 - Agenda: 4 Hours

| Time | What happens |
|------|-------------|
| 09:30 | Sync, branch, start the estate deploying in the background |
| 09:45 | **Part 1:** Learn about signals and alarms. Design your 7 alarms (Lab 1). |
| 10:20 | **Part 2:** Write the dashboard and alarms in code (Lab 2). Deploy and test. |
| 11:10 | Break (15 min) |
| 11:25 | **Part 3:** The incident — inject, investigate, write your finding (Lab 3). |
| 12:20 | **Part 4:** IAM review and cost review (Lab 4). Fix and deploy. |
| 13:10 | Review a neighbour's work, clean up all four stacks, Day 10 preview |

---

## Slide 6 - Lab 0: Sync and Start Estate

**Step 1 — Start your environment and push yesterday's work:**
```bash
source .venv/bin/activate && source day1/scripts/env.sh <id>
git add day8; git commit -m "m8: $L"; git push
```
This activates your Python virtual environment, sets environment variables, and pushes Day 8 work. Three separate git commands are chained so the push runs even if there's nothing new.

**Step 2 — Get the latest code and create today's branch:**
```bash
git checkout main && git pull
git checkout -b day9-$L
pip install -q -r requirements.txt
```
`git pull` downloads today's `day9/` folder. `pip install` adds PyYAML — needed because the test checker reads your YAML template to verify it.

**Step 3 — Run the scoreboard:**
```bash
python3 day9/tests/run_tests.py
```
**Expected:** `Day 9: dashboard 1/6, alarms 0/4 → NOT READY`
This is intentional — you haven't written the template yet. `1/6` means only the starter widget is there. You'll get it to `6/6` in Lab 2.

**Step 4 — Confirm you're in the right AWS account:**
```bash
export AWS_PROFILE=accelya
aws sts get-caller-identity --query Account --output text
```
Prints your Pluralsight sandbox account number. Always verify before deploying.

**Step 5 — Deploy all three estate stacks at once:**
```bash
bash day9/scripts/deploy_estate.sh $L
```
This script starts three `sam deploy` commands at the same time (they run in the background while you do Lab 1). Instead of waiting 13 min × 3 = 39 minutes, all three finish in ~13 minutes total.

**Expected:** `ESTATE READY` after about 13 minutes.

**Step 6 — Load the stack names into environment variables:**
```bash
source day9/scripts/env.sh $L
```
**Expected:** Four lines printed — `batch`, `container`, `events`, `ops` — each showing the stack name and key resource names (bucket, cluster, queue, etc.) so other scripts know where to look.

---

## Slide 7 - Part 1 Intro: Signals and Thresholds

Part 1 is about understanding what your system is already telling you, and how to turn one of those signals into a promise that a person will look when something goes wrong.

Three concepts:
- What are metrics, logs, and events — and when do you use each?
- What signals does each part of the estate already emit?
- What are the 7 settings inside every alarm, and why each one is a real decision?

---

## Slide 8 - Concept 1: Metrics, Logs, Events

Your system produces three different types of information as it runs. Think of them like three different tools a doctor uses:

**Metrics — the numbers on a monitor**
A metric is a number recorded once per minute. For example: "Lambda was called 50 times this minute" or "the SQS queue had 3 messages at 2:05pm." AWS automatically collects many of these for free (like Lambda errors or SQS queue depth). You can also create your own custom metrics using EMF (explained below). Metrics are great for alarms and dashboards because they're fast and cheap. But a metric can only tell you *how many* or *how often* — not *which one* or *why*.

**Logs — the written record of what happened**
A log line is a JSON record your code writes when something happens. For example: `{"message": "file.processed", "correlation_id": "g01-d9-001", "file": "day5.csv"}`. Logs tell you exactly which file, which PNR, which error. They're the place where you find the answer after an alarm wakes you up. The downside: searching logs is slower and costs money per GB scanned.

**Events — the instant notifications**
An event is a message that AWS sends the moment something changes state. For example, when a Fargate container task finishes, ECS automatically publishes an event to EventBridge saying "task X stopped with exit code 1." You don't have to poll or check — the notification arrives on its own. Events are great for reacting immediately to things that happen in AWS infrastructure (like a container failing), not just your code.

**How they work together — an example:**
Imagine the refund decider stops working at 3am.
1. A **metric** (SQS oldest message age) crosses 300 seconds → an **alarm** fires → a message lands in the ops inbox SQS queue.
2. The on-call person opens the **dashboard** (metrics) and sees the queue age is rising but Lambda errors are zero.
3. They run a **logs** query with the `correlation_id` and find `ERROR event.retrying` with `error_code: ThrottlingException`.
4. Meanwhile, 10 minutes ago, an **event** from ECS arrived in the inbox saying the enrich job also failed.

**What is EMF (Embedded Metrics Format)?**
Normally, to create a custom metric you'd make a separate API call to CloudWatch. EMF is a shortcut: you embed the metric data inside your log line in a special format. When CloudWatch ingests the log, it automatically extracts the metric too. So one `print(json.dumps(...))` creates both a log record AND a custom metric. Day 8's inference logging uses this — each scored decision is both a log line and a data point on the dashboard.

**Key rule — silence is also a signal:**
If a Lambda that runs every hour suddenly produces no log lines and no metrics, something is wrong. A log search won't find it (there's nothing to find), but a metric showing zero invocations will catch it.

---

## Slide 9 - Concept 2: The Estate's Signals

Each of the three systems in the estate leaves a different kind of trace. Here's what each one already emits without any extra code:

**Batch system (Day 4 — file validator):**
AWS automatically records: how many times Lambda ran (`Invocations`), how many times it failed (`Errors`), how many times it was rejected because too many were running at once (`Throttles`), and how many events were dropped because concurrency was zero (`AsyncEventsDropped`).
Your logging contract writes: `file.received` (a file arrived), `file.processed` (it was validated), `zone.written` (it was sorted into the right folder).

**Container system (Day 5 — enrich job):**
Fargate containers don't have an `Errors` metric — they're not long-running services, they just run once and stop. The only signal is the ECS state-change event that fires when the task stops, which includes the exit code. Your logging contract writes: `job.started`, `job.finished` (with record count), or `job.failed` (with exit code and error type).

**Real-time system (Days 6–8 — refund decider):**
AWS automatically records: how many messages are in the SQS queue (`ApproximateNumberOfMessagesVisible`), how old the oldest message is (`ApproximateAgeOfOldestMessage`), how many are in the DLQ, and how many times Lambda errored. SageMaker records how many inference calls were made.
Your logging contract writes: `refund.decided`, `event.retrying` (a record failed and will be retried), and `inference.*` messages — these also create EMF custom metrics.

**The ops inbox — one place to look:**
Every alert from CloudWatch alarms AND every container task that exits with a non-zero code gets sent to one SNS topic → one SQS queue. `ops_inbox.py` reads that queue. Instead of checking CloudWatch alarms in one tab, ECS in another, and SQS in a third — you check one inbox.

**Important quirk about the decider:**
If the decider Lambda fails to process one record in a batch of 10, it uses `ReportBatchItemFailures` to tell SQS "retry just that one record." From Lambda's perspective, the overall invocation "succeeded" — so the `Errors` metric stays at zero. The only way to see this is the rising queue age: the failed record keeps getting retried, sitting in the queue, making it older.

---

## Slide 10 - Concept 3: Anatomy of an Alarm

Think of a CloudWatch alarm like a smoke detector in your house. A smoke detector watches one thing (smoke level). When it crosses a level you've set, it rings. But unlike a basic smoke detector, a CloudWatch alarm has 7 settings — and each one is a real decision you make. Getting them wrong means either waking people up for no reason, or missing a real problem.

Here are all 7 settings explained simply:

---

**Setting 1 — Which metric, and how to summarise it (Metric + Statistic)**

First, choose WHAT to watch. For example: "the age of the oldest message sitting in the SQS queue." AWS records this number every minute. But within that one minute, there might be many readings. You have to tell the alarm how to turn all those readings into one number:
- **Maximum** = take the highest reading in that minute. Good for queue age — even one spike matters.
- **Average** = take the average. Can hide a brief spike — not ideal for catching sudden problems.
- **Sum** = add all readings up. Good for counting things like total errors.

In this estate: the queue age alarm uses **Maximum**, because if the queue spiked for even 10 seconds, something is stuck.

---

**Setting 2 — How often to check (Period)**

The alarm doesn't watch in real time — it checks once per "period." You choose the length:
- **60 seconds** = check once per minute. Catches problems fast, but evaluates more often.
- **300 seconds** = check once every 5 minutes. Slower to notice problems, but cheaper and less noisy for things that change slowly.

Think of it like checking your phone for new messages: checking every minute catches things fast, but checking every 5 minutes is less disruptive if nothing urgent is expected.

---

**Setting 3 — How many bad checks before ringing (Evaluation Periods)**

This prevents false alarms from one-off blips. You set it as "X out of Y checks must be bad before the alarm fires":
- **"1 of 1"** = fire immediately when one check crosses the threshold. Use for things that should NEVER happen, like a container exiting with an error.
- **"2 of 3"** = fire only if 2 out of the last 3 checks are bad. Use for things like queue age — a one-minute spike might just be a brief burst of traffic, not a real stuck message.

Real-world analogy: a fire alarm set to "2 of 3" would wait to confirm the smoke appears twice before ringing — reducing false alarms when someone burns toast.

---

**Setting 4 — The actual number to compare against (Threshold)**

This is the line the metric must cross to trigger the alarm. The most important rule: **this number must come from a real fact in your system, not a guess.**

Bad example: "Let's say 500 seconds because it sounds reasonable."
Good example: "300 seconds — because the SQS visibility timeout is 180 seconds, and a stuck PNR group could be held up to 300 seconds before the DLQ catches it. That's the worst acceptable wait."

Every threshold in this estate comes from a real setting (a timeout, a limit, a measured fact) — not a blog post or a round number.

---

**Setting 5 — What to do when there's no data (Missing Data Treatment)**

At night, when no airline cancellations are coming in, your queues are empty and your Lambdas aren't running. That means CloudWatch has NO data points to evaluate. What should the alarm do?

- **`notBreaching`** = treat silence as "OK." This is correct for traffic metrics — no flights at 3am is normal, not an emergency.
- **`breaching`** = treat silence as "ALARM." Use this only for a heartbeat metric — something you expect to see every hour. If it stops, that's a real problem.

Using `breaching` on a traffic metric would wake someone up every quiet night for no reason.

---

**Setting 6 — Combining metrics with a formula (Metric Math)**

Sometimes one number isn't enough. You can write a simple formula combining two metrics.

The most important use: **the volume guard on ratio alarms.**

Imagine you alarm when `error_rate > 10%`, where `error_rate = errors ÷ total_calls`. Now suppose it's 3am, the SageMaker endpoint just woke up from idle (a "cold start"), and the first request timed out. That's 1 error out of 1 call = 100% error rate → alarm fires → someone is woken up at 3am for a single cold start.

The fix: `IF(total_calls >= 10, errors ÷ total_calls, 0)`. This says: "Only calculate the error rate if there have been at least 10 calls. If fewer than 10, return 0 (no alarm)." A cold start with 1 call produces 0 → no alarm. A real outage with 50 calls where 20 fail → 40% error rate → alarm fires correctly.

---

**Setting 7 — What to do when the alarm fires or recovers (Actions)**

You set two things:
- **AlarmActions** = what to do when the threshold is crossed (the bad state). In this estate: send a message to the ops SNS topic → it lands in the ops inbox SQS queue.
- **OKActions** = what to do when the alarm returns to normal (the recovery). Also send a message to the ops inbox.

Why OKActions matters: without it, the on-call person gets paged at 3am but never knows if the problem fixed itself or is still happening. With OKActions, they get a second message: "it's over." That lets them go back to sleep without manually checking.

---

**What happened in rehearsal (the real lesson):**
During a test run, 4 out of 7 calls hit a cold SageMaker endpoint and fell back to `MANUAL_REVIEW`. Without the volume guard, the alarm fired immediately — 4/7 = 57% error rate looks like an outage. With `IF(total >= 10, ratio, 0)`, the same 4 calls produced a rate of 0 (below the 10-call minimum), and nobody was paged. Cold starts are now invisible to the alarm by design.

---

**Five key rules from the PPT — applied to your alarms:**

**Rule 1 — Thresholds must come from facts, not guesses**
The 300-second threshold for queue age isn't a random number. It comes from: SQS visibility timeout = 180 seconds. If a PNR group is stuck behind a failed message, the worst-case wait before the system retries is close to 300 seconds. That's the fact behind the number. Every threshold in your 7-alarm table must have a similar justification — a timeout setting, a measured value, or a known limit from the system.

**Rule 2 — Count alarms flip back quickly — always read the history**
An alarm like "Lambda Errors > 0" fires the moment one error happens, but then returns to OK in the next minute if no more errors occur. This means you can easily miss it — by the time you open CloudWatch, the alarm is green again. Always run `alarms.py --history` (not just `alarms.py`) to see alarms that fired and recovered. A flipped-and-recovered alarm is still a signal worth investigating.

**Rule 3 — Quiet is NOT the same as healthy**
When no traffic is running (overnight, during a break), metrics like queue depth and Lambda invocations produce no data at all. The alarm setting `notBreaching` treats that silence as "OK" — which is correct for traffic metrics, because no flights = no events = no metrics is perfectly normal.
But for a **heartbeat** (a metric you expect to see regularly, like a scheduled job that runs every hour), silence IS a problem. For a heartbeat, use `breaching` — if the expected signal stops arriving, the alarm fires.
Simple rule: traffic metric → `notBreaching`. Heartbeat metric → `breaching`.

**Rule 4 — Ratio alarms need a minimum volume**
If you divide errors by total calls to get an error rate, then 1 error out of 1 total call = 100% error rate. That's mathematically correct but practically useless — one cold start at 3am would page someone. Before calculating any ratio alarm, decide the minimum number of calls needed before the ratio means anything. In this estate: `IF(total_calls >= 10, errors/total_calls, 0)`. Below 10 calls, the alarm produces 0. Above 10 calls, the real ratio is calculated. You must decide that minimum number — and write why you chose it.

**Rule 5 — Lab 1 gives you three alarms, you design four**
Three alarms for the real-time system (m8) are already given to you — their metrics, thresholds, and settings are pre-filled. Your job is to design the remaining four alarms (covering batch, container, and anything else you identify). For each of your four alarms, the fact behind the threshold number must be written down — not "I picked 5 minutes because it felt right" but "5 minutes because the ECS task timeout is 4 minutes, so if it's still running at 5 it's stuck."

---

## Slide 11 - Demo 1: One Round of Traffic End to End

The trainer runs one complete round through the entire estate to show what a healthy system looks like on the dashboard and in logs.

**Step 1 — Check all 7 alarms are OK before starting:**
```bash
source day9/scripts/env.sh trainer
python3 day9/scripts/alarms.py
```
**Expected:** `7 alarm(s), 0 in ALARM` — all green before any traffic.

**Step 2 — Send 8 events through the full pipeline:**
```bash
python3 day9/scripts/traffic.py --run trainer-d9-001
```
This simulates 8 airline cancellation events. Each one goes: HTTP POST to API Gateway → SQS FIFO queue → Lambda decider → SageMaker for a risk score → decision written back. At the same time, one S3 file is "uploaded" to trigger the batch system, and one container run is triggered.

**Expected:** `events 8: HTTP 200: 8` — all 8 got an HTTP 200 (accepted). Plus batch and container task confirmations.

**Step 3 — Wait 2 minutes, then see what log messages appeared:**
```bash
sleep 120; python3 day9/scripts/insights.py by_message 10
```
Waits 2 minutes for logs to arrive in CloudWatch (there's a small ingestion delay), then queries all three log groups and counts messages by type.

**Expected:** `m4 file.processed · m5 job.finished · m8 refund.decided ×8, inference.scored` — every component logged that it did its job.

**Step 4 — Trace this one specific round end to end:**
```bash
python3 day9/scripts/insights.py trace 10 --run trainer-d9-001
```
Searches all three log groups for lines where `correlation_id` contains `trainer-d9-001`. Shows them in timestamp order — so you see the batch step, the container step, and each of the 8 PNR decisions in the order they happened.

**Step 5 — Look at the dashboard:**
Go to CloudWatch → Dashboards → `accelya-m9-trainer`. You'll see 7 panels from left to right: batch invocations, container task events, SQS queue depth, queue age, DLQ count, SageMaker errors, and a log table showing warnings/errors.

---

## Slide 12 - Lab 1: What Should Wake Someone Up?

**Your mission:**
1. The AI assistant (Prompt Part 0) reads the m8 template, model card, and m9 rules to understand the system's limits and timeouts.
2. Fill in `day9/design/m9-lab1-<you>.md` with 7 alarms. For each alarm: what metric, what threshold, what period, what missing-data choice, and — most importantly — the FACT behind the threshold number.
3. Answer 4 questions: How long before the DLQ alarm fires? What happens during a cold start? What does "per-record failure" mean for the error metric? What happens when an S3 file is never uploaded?
4. Pick one alarm you would NOT page someone at night for — and say why.

**Example of a threshold backed by a fact:**
"Queue age > 300 s" — reason: the visibility timeout is 180 s. A stuck PNR group could wait up to 300 s. After that, the message will either be retried or we have a bigger problem.

**Stretch question:** The age alarm says 300 s. A message is stuck behind a "poison pill" (a message that always fails). How long before the DLQ alarm fires? Answer: 5 retries × 180 s each = 900 s = 15 min. So the DLQ alarm fires about 10 minutes after the age alarm.

---

## Slide 13 - Part 2 Intro: Dashboard and Alarms as Code

The goal of Part 2: write the dashboard and alarms in a SAM template so they can be deployed, versioned in git, reviewed, and deleted — just like any other infrastructure.

The m9 (ops) stack is special: it has no Lambda functions, no queues, no buckets. It only *reads* the other stacks' metrics and log groups by name. It's a pure "operations" stack — monitoring without workload.

Part 2 covers:
- How to define a CloudWatch dashboard in a YAML template as a JSON string
- How to route both alarm notifications AND container failures to one SQS inbox
- What each alarm is blind to (what it CAN'T catch) — important for designing overlapping coverage

---

## Slide 14 - Concept 4: A Dashboard in a Template

**The basic idea:**
In CloudFormation/SAM, a dashboard is defined as one big JSON string inside the template. You list widgets (panels) in that JSON — each widget says what metric to show, where on the grid to put it, and how to display it.

**Why put a dashboard in a template?**
So it's reviewed in git like any other change, deployed consistently for every learner, and deleted when you clean up. No manual clicking in the console.

**The `!Sub` trick:**
`!Sub` is a CloudFormation feature that replaces `${LearnerId}` and `${AWS::Region}` in the string with the real values at deploy time. So `accelya-m8-${LearnerId}-refund-events.fifo` becomes `accelya-m8-g01-refund-events.fifo` for learner `g01` and `accelya-m8-k02-refund-events.fifo` for learner `k02`. Same template, different dashboards per learner.

**One widget explained (the SQS events queue panel):**
```yaml
{"type": "metric",
 "x": 16, "y": 2, "width": 8, "height": 6,
 "properties": {
   "title": "Events queue: depth, oldest age, DLQ",
   "stat": "Maximum", "period": 60,
   "metrics": [
     ["AWS/SQS", "ApproximateNumberOfMessagesVisible",
      "QueueName", "accelya-m8-${LearnerId}-refund-events.fifo"],
     [".", "ApproximateAgeOfOldestMessage", ".", ".", {"yAxis": "right"}],
     [".", "ApproximateNumberOfMessagesVisible", ".",
      "accelya-m8-${LearnerId}-refund-events-dlq.fifo"]
   ]}}
```

- `"type": "metric"` — this is a graph widget (there's also a `"log"` type for text tables)
- `"x": 16, "y": 2, "width": 8, "height": 6` — position and size on the grid (the grid is 24 units wide)
- `"stat": "Maximum"` — show the highest value each minute, not the average
- `"period": 60` — one data point per minute
- Each row in `"metrics"` is one line on the graph. The first specifies the full path: namespace (`AWS/SQS`), metric name, dimension name (`QueueName`), dimension value (the queue name). The `"."` on subsequent rows means "same as the row above" — shorter to write.
- `{"yAxis": "right"}` — puts this metric on the right y-axis (useful when two metrics have very different scales, like message count vs age in seconds)

**What the checker verifies:**
`run_tests.py` reads your template and checks that the right metric names and queue names are present. It doesn't check the layout or titles — just that the right data is being displayed.

**Important:** JSON has no comments and no trailing commas. One mistake and the entire deploy fails with "DashboardBody is not valid JSON."

---

## Slide 15 - Concept 5: One Inbox for Alarms and Events

**The problem:**
CloudWatch alarms send notifications through SNS. But ECS container task failures are EventBridge events — a completely different system. Without something to unify them, you'd have to check two different places.

**The solution:**
Both CloudWatch alarms AND EventBridge task-failure events are routed to ONE SNS topic → ONE SQS queue. `ops_inbox.py` reads that queue. One place, one script.

**The flow:**
```
7 CloudWatch Alarms ──────────────────────→ SNS ops-alerts topic
                                                      ↓
ECS Task Stop (non-zero exit) → EventBridge rule → SNS ops-alerts topic
                                                      ↓
                                              ops inbox SQS queue
                                              (ops_inbox.py reads this)
```

**The EventBridge rule — what it matches:**
```yaml
TaskFailedRule:
  EventPattern:
    source: [aws.ecs]
    detail-type: [ECS Task State Change]
    detail:
      clusterArn: [arn:…:cluster/accelya-m5-<id>]
      lastStatus: [STOPPED]
      containers: {exitCode: [{anything-but: 0}]}
```

This rule says: "Listen to ECS events. When a task in this specific cluster stops (`STOPPED`), and the exit code is anything except 0 (meaning: not success), send it to the ops SNS topic." Exit code 0 (success) is ignored — no alert needed.

**An important limitation:** A container that NEVER starts (e.g., can't pull the image from ECR) has no exit code — it never ran any code. This rule only matches tasks that ran and exited with a failure. A task that couldn't pull its image shows up in `stoppedReason` but NOT in the inbox.

**The SNS topic policy:**
By default, only the account owner can publish to an SNS topic. When you add EventBridge as a publisher, you must rewrite the policy to include ALL publishers: the account itself, CloudWatch, AND `events.amazonaws.com`. Editing the existing policy (instead of replacing it) is a common mistake that breaks delivery.

**How `ops_inbox.py` works:** It reads messages, sorts them by time, prints them, then DELETES them (SQS messages must be explicitly deleted after reading). If you run it twice, the second run shows nothing — the first run already deleted the messages.

---

**Five key rules from the PPT for Slide 15:**

**Rule 1 — Matched ≠ Delivered**
The EventBridge metric `TriggeredRules` counts how many times an event matched your rule. But a match does NOT guarantee the message reached the ops inbox SQS queue. The SNS topic might have a wrong policy, the SQS subscription might be misconfigured, or the message might have expired. The only way to truly prove the event arrived is to run `ops_inbox.py` and see the message printed. Always check the inbox, not just the metric.

Real-world analogy: a parcel being scanned at the warehouse (matched) is not the same as it being delivered to your door (delivered). The scan count goes up, but you still need to check your doorstep.

**Rule 2 — Exits only — a task that never starts is invisible**
The EventBridge rule only fires when a container task actually ran and then stopped with a non-zero exit code. If the container couldn't even start — for example, it couldn't pull its Docker image from ECR because of a network issue or wrong image name — it never runs any code and never produces an exit code. This means the rule never matches, nothing arrives in the inbox, and you get no alert at all. This is the blind spot of `container-task-failed`. You'd only notice from the ECS console or a separate `stoppedReason` check.

**Rule 3 — The event carries useful context**
When a container task stops and the EventBridge rule matches, the event message sent to the inbox contains more than just "task failed." It includes:
- **Task definition revision** — which exact version of your container code was running
- **Exit code** — the number your code returned (e.g., `1` for a general error, `2` for bad input)
- **Stopped reason** — a text description from ECS of why the task stopped (e.g., "Essential container in task exited")
- **CORRELATION_ID** — the same ID your code logged, so you can immediately search CloudWatch for all log lines from that exact task run

This means when you open the inbox, you already have enough information to start the investigation — you don't need to go hunting in ECS first.

**Rule 4 — OKActions: the all-clear also arrives**
When a CloudWatch alarm fires, the ops inbox gets a message. When that same alarm recovers (goes back to OK), the inbox gets another message — the "all-clear." This is set via `OKActions` in the alarm definition (the same SNS topic as `AlarmActions`). Without this, the on-call person gets woken up at 3am, checks the system, sees the alarm is now green, but doesn't know if it recovered on its own or if something is still wrong. With OKActions, they get a second inbox message: "alarm X is now OK." They know the problem self-resolved and can go back to sleep.

**Rule 5 — Read once, sorted, then deleted**
`ops_inbox.py` does three things in order:
1. **Reads** all messages currently in the ops inbox SQS queue
2. **Sorts** them by the time they were sent (so you see the oldest alert first, in the order things happened)
3. **Deletes** each message after printing it

The deletion is important: SQS messages don't disappear automatically when you read them — you must explicitly delete them. `ops_inbox.py` does this for you. The consequence: if two people run it at the same time, one gets some messages and the other gets the rest. And if you run it a second time, the inbox is empty — the first run already consumed everything. This is by design: the inbox is a "consume once" queue, not a log you can re-read.

---

## Slide 16 - Concept 6: What Each Alarm Can't See

Every alarm watches exactly one number. That means every alarm has a "blind spot" — a failure that won't move that number.

**`inference-error-rate` alarm** (watches: `no_model decisions ÷ total decisions`, minimum 10 calls)
- **Catches:** SageMaker is down or timing out — decisions fall back to `MANUAL_REVIEW` at a high rate.
- **Misses:** A wrong model that returns confidently wrong answers (it answers fast, so the error rate looks fine). Also misses a cold-start wave by design — the volume guard (`>= 10`) prevents it from alarming.

**`container-task-failed` alarm** (watches: how many times the EventBridge task-failed rule was triggered)
- **Catches:** A container that ran and exited with a non-zero code.
- **Misses:** A container that never started (no exit code, no match). Also misses a container that's just very slow — it's still running, not stopped.

**`decider-errors` alarm** (watches: Lambda `Errors` + `Throttles`)
- **Catches:** Lambda crashes or gets throttled.
- **Misses:** A single record in a batch that fails and is retried using `ReportBatchItemFailures`. Because the overall Lambda invocation "succeeded," the `Errors` count stays at 0. The only sign is the queue age slowly rising.

**`batch-failures` alarm** (watches: Lambda `Errors` + `Throttles` + `AsyncEventsDropped`)
- **Catches:** Lambda failing, being throttled, or having S3 events dropped due to concurrency = 0.
- **Misses:** A file that was never uploaded. If the file never arrives in S3, Lambda is never triggered, so there are no metrics at all — only silence.

**`m8-oldest-message-age` alarm** (watches: how old the oldest unprocessed message is, threshold 300 s)
- **Catches:** A message stuck in the queue — the decider can't process it, keeps retrying, and the queue age rises.
- **Misses:** A message that fails fast and goes straight to the DLQ before the age crosses 300 s. The DLQ is covered by a separate alarm.

**Key lesson from rehearsal:**
When reserved concurrency was set to 0, Lambda `Throttles` stayed at 0 (counter-intuitive). The S3 event was dropped as `AsyncEventsDropped: 1` instead. So "not throttled" did NOT mean "not broken."

**The rule for designing alarms:** Every alarm should have a known blind spot written next to it. Then check: is the blind spot covered by another alarm? Three overlapping alarms for a stuck decider (age, depth, DLQ) is deliberate — not redundant.

---

**Five key rules from the PPT for Slide 16:**

**Rule 1 — Partial failures hide inside a "successful" Lambda invocation**
Imagine the decider Lambda receives a batch of 10 messages. It processes 9 successfully but fails on 1. Using `ReportBatchItemFailures`, it tells SQS "retry just message 7" and returns a success response for the other 9. From Lambda's point of view, the invocation succeeded — so the `Errors` metric stays at 0. From CloudWatch's point of view, nothing is wrong. But message 7 is stuck in the queue, being retried over and over, making the queue age slowly rise. The only alarm that catches this is `m8-oldest-message-age`. This is why watching Lambda `Errors` alone is not enough for the decider — you must also watch queue age.

**Rule 2 — Dropped is completely different from throttled**
When Lambda has reserved concurrency set to 0, it refuses all new invocations. You might expect this to show up as `Throttles` going up — but it doesn't. When an **async** invocation (like an S3 event triggering Lambda) is refused because concurrency is 0, AWS doesn't throttle it and retry — it **drops** it immediately and records it as `AsyncEventsDropped`. The event is gone. `Throttles` stays at 0. If your alarm only watches `Throttles`, it will never fire for this scenario. You must also watch `AsyncEventsDropped`. This was proven in rehearsal and is the reason the `batch-failures` alarm watches both.

**Rule 3 — Overlapping alarms are deliberate, not redundant**
For a stuck decider (a message that keeps failing and retrying), THREE different alarms will eventually fire:
- `m8-oldest-message-age` — fires first, at ~7 minutes, as the stuck message gets older
- SQS `ApproximateNumberOfMessagesVisible` depth alarm — fires as more messages pile up behind the stuck one
- `m8-dlq-not-empty` — fires last, at ~18 minutes, when the message finally exhausts its retries and moves to the DLQ

Having three alarms for one fault is intentional. Each catches it at a different stage. If the first alarm is missed or ignored, the second and third still fire. This is called "defence in depth" — multiple overlapping signals so nothing slips through undetected.

**Rule 4 — Every alarm description must start with "Runbook -"**
In CloudWatch, each alarm has an `AlarmDescription` field. The convention in this estate is to start it with `Runbook -` followed by what the on-call person should look at first. For example: `"Runbook - check insights.py errors 15, then trace the latest run ID"`. This turns the alarm itself into a mini instruction card. When someone gets woken up at 3am, they don't need to remember or find documentation — the alarm message tells them the first step. `run_tests.py` checks that all four of your alarms follow this format.

**Rule 5 — Lab 2 checker verifies four specific things per alarm**
When you run `python3 day9/tests/run_tests.py`, it doesn't just count alarms. For each of your four alarms it checks:
- **Name** — does it follow the `accelya-m9-<id>-…` naming convention?
- **Actions** — does it have `AlarmActions` pointing to the ops SNS topic? Does it also have `OKActions`?
- **Runbook** — does `AlarmDescription` start with `Runbook -`?
- **Missing data** — is the `TreatMissingData` setting explicitly set (not left as the AWS default)?

All four must pass for each alarm before the checker shows `alarms 4/4`. You cannot deploy until this passes.

---

## Slide 17 - Lab 2: One Dashboard, Four Alarms

**Your mission:**
1. Use Prompt Part A to generate 5 dashboard widgets (in data-flow order: batch → container → SQS queue → SQS age → SageMaker) and 4 alarms in `day9/template.yaml`, using the thresholds you chose in Lab 1.
2. Run `python3 day9/tests/run_tests.py` until it shows `dashboard 6/6, alarms 4/4`. Then commit and push.
3. Run `sam deploy` to create the m9 stack. Run `alarms.py` — should show 7 alarms (3 pre-built from m8 + your 4), all OK.
4. Run one round of traffic, wait 2 minutes, then check `by_message` and `trace`. Open the dashboard — every panel should show this round's data.

**Stretch:** Add a 5th alarm on the Day 4 processor DLQ (`accelya-m4-<id>-processor-dlq`). Of the 5 fault types in Concept 9, which one would this catch first?

---

## Slide 18 - Lab 2: Step-by-Step Playbook

**Step 1 — Confirm the template passes before you deploy:**
```bash
python3 day9/tests/run_tests.py
```
**Expected:** `Day 9: dashboard 6/6, alarms 4/4 → READY TO DEPLOY`
Do not deploy until this passes. The checker reads your YAML and verifies every metric name, queue name, and alarm setting.

**Step 2 — Deploy the m9 ops stack:**
```bash
(cd day9 && sam deploy --template-file template.yaml \
  --stack-name $S9 $F \
  --parameter-overrides LearnerId=$L)
```
**What gets created:**
- CloudWatch Dashboard (`accelya-m9-<id>`) — your 6 panels
- 4 CloudWatch Alarms (your ones from Lab 1)
- SNS Topic (`accelya-m9-<id>-ops-alerts`) — the alert hub
- SQS Queue — the ops inbox
- EventBridge Rule — routes ECS failures to SNS
- SNS Topic Policy — allows CloudWatch + EventBridge to publish

**Expected:** Completes in under 1 minute (this stack is tiny — no Lambda, no containers).

**Step 3 — Verify 7 alarms and all OK:**
```bash
python3 day9/scripts/alarms.py
```
**Expected:** `7 alarm(s), 0 in ALARM` — the 3 m8 alarms plus your 4 new ones, all green.

**Step 4 — Run one round of traffic:**
```bash
python3 day9/scripts/traffic.py --run $L-d9-001
```
**Expected:** `events 8: HTTP 200: 8 · batch · container task` — 8 events accepted, batch triggered, container task launched.

**Step 5 — Check logs and trace:**
```bash
sleep 120
python3 day9/scripts/insights.py by_message 10
python3 day9/scripts/insights.py trace 10 --run $L-d9-001
```
**Expected:** `file.processed · job.finished · refund.decided ×8 · inference.scored` and a full trace of this round across all three systems.

---

## Slide 19 - Lab 2: Checkpoint Before the Break

**You're ready to continue if:**
- `run_tests.py` shows `dashboard 6/6, alarms 4/4`
- `accelya-m9-<id>` is deployed; `alarms.py` shows 7 alarms, 0 in ALARM
- One round of traffic traced across m4, m5, and m8
- Dashboard shows data on every panel
- Pushed to git

**If you see errors:**

| Error message | What it means | Fix |
|--------------|--------------|-----|
| `DashboardBody is not valid JSON: line 41` | Trailing comma or a `#` comment inside the JSON block | Remove it — JSON allows neither |
| `missing: AlarmActions → ops-alerts topic` | Alarm not connected to the SNS topic | Copy the topic ARN from the template comment; add OKActions too |
| `Invalid Policy … events.amazonaws.com` | You edited the topic policy and removed something | Restore the OpsTopicPolicy block from git: `git checkout -- day9/template.yaml` |
| `ESTATE NOT READY` | One of the three estate stacks failed to deploy | Check `day9/runs/estate-<lane>.log`, fix the issue, run `deploy_estate.sh` again — it's safe to re-run |

---

## Slide 20 - Part 3 Intro: The Incident

Part 3 is a simulation of a real production incident. The trainer secretly uses `incident.py inject <code>` to break one thing in your estate — but doesn't tell you what or where. You get only a code number.

Your job: using only the signals your system already emits (alarms, logs, metrics), figure out which boundary broke and what the evidence is. Write it down before anyone tells you.

The rule: **name the broken arrow before you touch anything.** A redeploy undoes the break — which means you'd never know the real cause. At 3am you have telemetry and a runbook, nothing else.

---

## Slide 21 - Concept 7: Symptom → Boundary → Evidence

A structured approach to diagnosing any AWS incident. Six steps, in order:

**Step 1 — Get the first lead**
Run `alarms.py --history` (shows all alarms that fired) and `ops_inbox.py` (reads the ops inbox). The first alarm is a *lead* — it tells you roughly where to look, not what's broken. Note its exact timestamp.

**Step 2 — Find where in the system**
Look at the dashboard. Which panel changed? Queue age rising? Lambda errors zero? Silence from one component? Compare what the alarm fired at vs what the logs and metrics show at that same time.

**Step 3 — Name the boundary**
Run `insights.py errors 15` and `insights.py by_message 15` to find error log lines. Name the specific arrow that broke: not "the decider" but "decider → SageMaker endpoint." The boundary is a `source → target` pair. That's actionable — you know exactly which service to check.

**Step 4 — Collect evidence**
Run `insights.py trace 15 --run <your-run-id>`. Find the specific log line at the boundary — it has an `error_type` and `error_code`. Find a metric reading that agrees with it. Then also look for one reading that would DISPROVE your theory and check it. If nothing disproves it, you're confident.

**Step 5 — Write the note BEFORE the reveal**
Two lines in `m9-incident-<you>.md`:
- "Boundary: `source → target`"
- "Evidence: [paste the log line and the metric reading]"

Commit and push. The git timestamp proves you wrote it before the reveal.

**Step 6 — Recover, don't just restore**
`incident.py restore` puts the configuration back — but it doesn't fix the queue or re-decide held refunds. Recovery means: run fresh traffic and trace it end to end, check all queues, and write a decision for every stuck message.

**Key mindset rule:**
"The decider is broken" is not useful. "The decider → SageMaker boundary is failing with `AccessDeniedException`" tells you exactly what to fix and what NOT to change.

---

## Slide 22 - Concept 8: Logs Insights Across the Estate

**What is CloudWatch Logs Insights?**
A query tool inside CloudWatch that lets you search log lines using a SQL-like language. You can query across multiple log groups at once — so one query searches m4, m5, and m8 logs simultaneously.

**The `insights.py` script** runs pre-saved queries from `day9/queries/` and prints the results. The queries use fields from the Day 2 logging contract.

**The errors query — always run this first:**
```
fields @timestamp, @log, level, message, correlation_id,
       error_type, error_code
| filter level = 'ERROR' or level = 'WARNING'
| sort @timestamp desc
| limit 40
```
This finds every WARNING and ERROR across all three systems, newest first. This is your first lead — look for a message that appears many times or one you've never seen before.

**The by_message query — run second:**
```
stats count(*) by @log, level, message
```
Groups log lines by their message field and counts each. A message that suddenly appears 50 times when it used to appear 0 times shows you exactly what changed.

**The trace query — run to confirm:**
```
filter correlation_id like '<run-id>'
```
Shows every log line from every component that belongs to one specific run, in time order. This is how you follow one request across batch, container, and real-time in one view.

**The lambda_health query — optional:**
```
filter @type = 'REPORT'
| stats max(@duration), pct(@duration, 95), max(@maxMemoryUsed) by @log
```
AWS Lambda automatically writes a `REPORT` line after each invocation with duration and memory usage. This query summarises Lambda health — useful if you suspect memory or timeout issues.

**How to use insights.py:**
```bash
python3 day9/scripts/insights.py trace 15 --run $L-d9-002
```
- `trace` — which query to use
- `15` — search the past 15 minutes (keep it short — you pay per GB scanned)
- `--run $L-d9-002` — substituted into the query as the correlation_id filter

**Two things to remember:**
1. There's a 1–2 minute delay before a new log line is queryable in Insights. If you see 0 results right after an event, wait a minute and try again.
2. Narrow your time window. `15` minutes costs much less than `1440` minutes (24 hours) for the same result.

---

## Slide 23 - Concept 9: Which Signal Comes First

Different problems produce different first signals at different speeds. Knowing this helps you investigate the right way:

**Problem: SageMaker model call times out**
You notice it because: the `inference-error-rate` alarm fires (errors ÷ calls > 10% with ≥10 calls). In logs: `WARNING inference.failed` with an `error_code`. Time from fault to alarm: about 2 minutes.

**Problem: S3 file is dropped (never processed by Lambda)**
You notice it because: `batch-failures` alarm fires when `AsyncEventsDropped` goes to 1. In logs: nothing — total silence from the batch system. Time from fault to alarm: about 3 minutes. Silence IS the evidence here.

**Problem: Container job fails to start or exits with error**
You notice it because: ECS publishes a state-change event → EventBridge rule matches → message arrives in ops inbox. In logs: `ERROR job.failed` with the exit code. Time from fault to alarm: about 2 minutes.

**Problem: One message keeps failing and retrying**
You notice it because: the queue age slowly rises (the failing message keeps being retried, getting older). In logs: `ERROR event.retrying` with `error_type` and `error_code`. Time from fault to alarm: about 7 minutes (the age threshold of 300 s takes time to cross).

**Problem: A message that can never succeed (poison pill)**
You notice it because: after 5 retries × 180 s each = 15 minutes, the message moves to the DLQ. The `m8-dlq-not-empty` alarm fires. Time from fault to alarm: about 18 minutes.

**What is a "poison pill"?**
A message that will always fail, no matter how many times it's retried — for example, a cancellation for a PNR that doesn't exist in the ticket table. No amount of retrying will fix it. It must be moved to the DLQ and handled manually (or deleted after investigation).

**What is FIFO queue ordering and why does it matter?**
SQS FIFO queues process messages in a "message group" strictly in order. All messages for the same PNR are in the same group. If one message for PNR `ABC123` is stuck retrying, ALL other cancellations for `ABC123` are blocked behind it — they can't be processed until the stuck one is resolved or moved to the DLQ.

---

## Slide 24 - Demo 2: Live Incident Investigation

The trainer injects a fault into their own estate and investigates it live, narrating each step.

**Step 1 — Inject and run traffic:**
```bash
python3 day9/scripts/incident.py inject <code>
python3 day9/scripts/traffic.py --run trainer-d9-002 --rounds 3
```
Sends 3 waves of traffic, 45 seconds apart. The fault is active during all three waves.

**Step 2 — Check symptoms:**
```bash
python3 day9/scripts/alarms.py --history
python3 day9/scripts/ops_inbox.py
```
Shows which alarm fired first and when. The inbox shows the full alarm message.

**Step 3 — Find the boundary:**
```bash
python3 day9/scripts/insights.py errors 15
python3 day9/scripts/insights.py by_message 15
```
One error message appears many times from one component. That's the boundary.

**Step 4 — Confirm with the trace:**
```bash
python3 day9/scripts/insights.py trace 15 --run trainer-d9-002
```
The specific log line at the broken boundary shows `error_type` and `error_code` — the two readings that prove the theory.

**Step 5 — Reveal, then restore:**
```bash
python3 day9/scripts/incident.py reveal   # tells you what was actually broken
python3 day9/scripts/incident.py restore  # puts configuration back
```
Recovery = run fresh traffic and trace it, then check all queues and write dispositions for anything left behind.

---

## Slide 25 - Lab 3: Your Incident

**Your mission:**
1. The trainer gives you a code (a number). Run `python3 day9/scripts/incident.py inject <code>`, then run `traffic.py --run <you>-d9-002 --rounds 3`.
2. Investigate for 10 minutes using `alarms.py --history`, `ops_inbox.py`, `insights.py errors 15`, `by_message 15`, `trace 15`. If no alarm fires in 3 minutes, that itself tells you: it's a slow fault. Use retry logs and queue-age widget.
3. Write two lines in `m9-incident-<you>.md` — the boundary and the evidence (paste the log line, not the code). Commit and push BEFORE `reveal`.
4. Run `reveal`, then `restore`, then recover: fresh traffic traced, all queues explained.

**Stretch:** Give your code to your neighbour and take theirs. Run both. Which of your 4 alarms fires first for their fault type?

---

## Slide 26 - Lab 3: Step-by-Step Playbook

**Step 1 — Inject the fault and send traffic:**
```bash
python3 day9/scripts/incident.py inject <code>
python3 day9/scripts/traffic.py --run $L-d9-002 --rounds 3
```
**Expected:** `incident <code> injected at …Z · three waves (about 2 minutes total)`

**Step 2 — Investigate every 1–2 minutes for up to 10 minutes:**
```bash
python3 day9/scripts/alarms.py --history
python3 day9/scripts/ops_inbox.py
python3 day9/scripts/insights.py errors 15
```
**Expected:** A lead — either an alarm fired, or you see `event.retrying` logs and rising queue age (slow faults don't alarm until ~7 min).

**Step 3 — Confirm the boundary:**
```bash
python3 day9/scripts/insights.py by_message 15
python3 day9/scripts/insights.py trace 15 --run $L-d9-002
```
**Expected:** One log message repeated many times from one component. The trace shows where it stops.

**Step 4 — Write your note, push, THEN reveal:**
```bash
git add day9/reviews/m9-incident-$L.md && git commit -m "m9 lab3: incident note" && git push
python3 day9/scripts/incident.py reveal
```
**Expected:** The reveal shows what was actually broken. Your git timestamp proves you wrote the note before seeing the answer.

**Step 5 — Restore configuration, then recover:**
```bash
python3 day9/scripts/incident.py restore
python3 day9/scripts/traffic.py --run $L-d9-003
sleep 180
python3 day9/scripts/insights.py trace 5 --run $L-d9-003
bash day9/scripts/queues.sh
```
**Expected:** Fresh run traced end to end. `queues.sh` shows all queue depths — each non-zero count needs a written explanation.

---

## Slide 27 - Lab 3: Recovery — Restored ≠ Recovered

`incident.py restore` puts the configuration back to what it was. But it does NOT:
- Empty the DLQ of messages that failed during the incident
- Re-decide refunds that were held or sent to `MANUAL_REVIEW`
- Replay files that were dropped

**What "recovered" actually means:**
1. A fresh run (`$L-d9-003`) goes all the way through — every component logs success
2. Every queue and DLQ is either at 0, or has a written decision for each message in it

**What to do with stuck messages, by fault type:**

**If the model timed out:**
The refunds that got `MANUAL_REVIEW` decisions during the outage stay as `MANUAL_REVIEW`. A person must review them. Run `python3 day9/scripts/inbox.py $INBOX` to see them. Write: "These 3 PNRs were scored as MANUAL_REVIEW during the outage and await human review."

**If a file was dropped from S3:**
Check the processor DLQ. Read the message to find the S3 object key. Confirm whether the file was processed after all (look in the right zone folder). If not, copy the file back to `raw/` to trigger reprocessing. Only then delete that specific DLQ message.

**If the container job failed to read its input:**
The job wrote nothing — there's no bad output to clean up. Note the failed task ID. The fresh run (with the fixed configuration) proves the problem is gone.

**If messages kept retrying and some went to the DLQ:**
If the DLQ has messages and they've been there more than 15 minutes, use the Day 6 redrive method: move them back to the source queue and let them retry now that the fault is fixed. Trace those PNRs to confirm they were decided.

**Rule: delete one, never purge**
SQS has a "Purge Queue" button that deletes ALL messages including ones currently in-flight (being processed). Never use it — you'll delete messages that are being handled correctly. Only delete individual messages you've verified.

---

## Slide 28 - Lab 3: Checkpoint Before Part 4

**You're ready to continue if:**
- Your incident note was committed BEFORE you ran `reveal` (check with `git log`)
- The note says `Boundary: X → Y` with two evidence readings
- Fresh run `$L-d9-003` traced all the way through m4, m5, and m8
- `queues.sh` output: every non-zero number has a written explanation
- All of this pushed to git

**Common problems:**

| Problem | What it means | Fix |
|---------|--------------|-----|
| No alarm after 3 minutes | Slow fault (retrying records or rising queue age) | Check `insights.py errors 15` and the queue-age widget; alarm comes at ~7 min |
| `insights.py: 0 row(s)` | Either too short a window or Insights hasn't caught up yet | Try `insights.py errors 15`, wait 1 minute |
| `an incident is already active` | You injected a fault and never restored it | Run `python3 day9/scripts/incident.py restore` first |
| `inbox empty, alarm in history` | A previous `ops_inbox.py` run already deleted the messages | Messages in SQS are deleted when read — they're gone |

---

## Slide 29 - Part 4 Intro: IAM and Cost

Before handing a system to operations, two reviews must happen:

1. **IAM review:** Does every role have ONLY the permissions it needs? No more, no less.
2. **Cost review:** Does every AWS service have its cost-controlling setting decided? Not defaulted, not guessed — decided with a fact.

A script does the analysis. A human makes the decisions and writes the reasons.

---

## Slide 30 - Concept 10: Least Privilege, Reviewed

**What is "least privilege"?**
Every IAM role should be allowed to do exactly the actions it needs on exactly the resources it needs — nothing broader. If a Lambda function only needs to write to its own log group, its role should only allow writing to that one log group, not all log groups in the account.

**The Day 4 problem:**
The `ProcessorRole` (the IAM role that the Day 4 Lambda uses) has `AWSLambdaBasicExecutionRole` attached. This is an AWS pre-made policy that grants `logs:CreateLogGroup`, `logs:CreateLogStream`, and `logs:PutLogEvents` on `*` — meaning ALL log groups in your entire AWS account. If someone hacks the Lambda or it has a bug, it could write to any log group it wants.

**The fix:**
Remove `AWSLambdaBasicExecutionRole` and add only the two specific actions it actually needs, scoped to the ARN of its own log group:

```yaml
# BEFORE — broad managed policy attached
ManagedPolicyArns: [ …/AWSLambdaBasicExecutionRole ]
# This gives: logs:CreateLogGroup/Stream, PutLogEvents on "*"

# AFTER — only what's needed, scoped to this function's log group
Policies:
  - PolicyName: zones
    PolicyDocument:
      Statement:
        - Effect: Allow
          Action:
            - logs:CreateLogStream
            - logs:PutLogEvents
          Resource: !GetAtt ProcessorLogGroup.Arn
          # !GetAtt gives the exact ARN of this stack's log group only
```

Note: `CreateLogGroup` is NOT in the list. The CloudFormation template creates the log group as a resource — Lambda never needs to create it.

**Why AWS managed policies are risky:**
AWS can change what a managed policy includes at any time. You can't scope it to one resource. When AWS adds a new permission to `AWSLambdaBasicExecutionRole` tomorrow, your Lambda gets it automatically — even if you didn't want it.

**When `*` on the Resource IS acceptable:**
Some AWS API calls literally have no resource ARN. For example, `ecr:GetAuthorizationToken` (getting a Docker login token) has no specific ECR repository ARN — it's account-wide by definition. For these, `Resource: "*"` is the only correct option. But you must write WHY it's `*`, not just leave it unexplained.

**How to prove the fix worked:**
After redeploying, run `bash day9/scripts/new_stream_check.sh`. It triggers a fresh Lambda invocation (which creates a new log stream) and verifies that `file.received` appears in that new stream. A new stream = `CreateLogStream` worked. Lines in it = `PutLogEvents` worked. Both actions proven without any other evidence.

---

## Slide 31 - Concept 11: The Estate's Cost Drivers

Every AWS service charges for something, and usually there's one setting that makes the biggest difference. The job is to decide each setting consciously — not leave it at the default.

**CloudWatch Logs**
Charged per GB ingested AND per GB stored per month. The key setting: **retention**. If you never set a retention period, logs are kept forever — you pay forever. The SageMaker endpoint log group is especially risky because it logs every inference call. Set retention on every group (the template uses 14 days for the estate).

**Lambda**
Charged per request AND per GB of memory × seconds running. The memory setting is the lever — more memory costs more per second, but can also run faster (fewer seconds). The right way: look at the `REPORT` lines in CloudWatch to see actual memory used, then set memory to 1.5× the peak. Never just pick 512 MB because it's the default.

**SQS**
Charged per API call, including empty polling calls. When a Lambda event source mapping polls an empty SQS queue, it still costs API calls. This doesn't go to zero overnight even if no messages are coming in. It's usually a small cost, but worth knowing.

**ECR + Fargate**
ECR charges per GB stored (images). Fargate charges per vCPU-second and per GB-of-memory-second while the task is running. Lifecycle rules on ECR (keep only the last 5 images) prevent old images from accumulating and charging storage. The task size (512 CPU, 1024 MB) was set based on the manifest showing 606 rows fit in 1 GB — not guessed.

**Athena**
Charged per TB of data scanned. The workgroup cut-off (100 MB per query) prevents a runaway query from scanning a huge amount and generating a large bill. It cancels the query at the limit.

**SageMaker Serverless**
Charged per GB-second of inference compute AND per GB of data processed. The memory setting affects both the cost per second AND the cold-start duration (more memory = faster cold start). Unlike a provisioned endpoint, there's no charge when idle — but the cold start can take 15–30 seconds.

**S3**
Charged per GB stored per month AND per GET/PUT request. Lifecycle rules on each zone (raw/, validated/, curated/) control how long files are kept — shorter retention = lower storage cost. But shorter retention means you can't investigate old incidents from your own data.

**CloudWatch custom metrics and alarms**
Charged per custom metric per month, per alarm per month, and for dashboard rendering. EMF dimensions matter: if you used `pnr` as a dimension, you'd have thousands of unique custom metrics (one per PNR) = thousands of dollars. Using `recommendation` and `model_version` as dimensions gives only a handful of unique combinations.

---

## Slide 32 - Demo 3: IAM and Cost Checklist

The trainer goes through the full review process live.

**Step 1 — List every role with its findings:**
```bash
python3 day9/scripts/iam_review.py
```
Shows every IAM role across m4, m5, m8: its trust policy (who can assume it), its managed policies, its inline policies, and flags every wildcard. Lines marked `FINDING` need a decision; `OK` means already reviewed.

**Step 2 — Fix the processor role and redeploy ONLY m4:**
```bash
(cd day4 && sam build && sam deploy --stack-name $S4 $F \
  --parameter-overrides LearnerId=$L)
```
Only m4 is redeployed — the other stacks stay running. `sam build` compiles/packages, then `sam deploy` updates the CloudFormation stack. Only the IAM role changes; everything else stays the same.

**Step 3 — Confirm the finding is gone:**
```bash
python3 day9/scripts/iam_review.py | grep -A3 ProcessorRole
```
`-A3` shows 3 lines after the match. The `FINDING` line should be gone.

**Step 4 — Prove both log actions work:**
```bash
bash day9/scripts/new_stream_check.sh
```
**Expected:** `NEW stream created after the fix · file.received in it: both actions proven`

**Step 5 — The cost checklist:**
```bash
python3 day9/scripts/cost_check.py
```
**Expected:** Each service listed as `WATCH` (needs a decision), `CHECK` (review this), or `OK` (already set correctly). You copy the template, fill in a decision and a dated price for each `WATCH` line.

---

## Slide 33 - Lab 4: IAM Review, One Fix, Cost Checklist

**Your mission:**
1. Run `iam_review.py` and copy the template to `m9-iam-review-<you>.md`. For every line marked `FINDING`, write "KEEP" or "FIX" with a specific reason (not "it's the default").
2. Use Prompt Part C to replace the processor's managed policy with two specific actions scoped to its own log group. Edit `day4/template.yaml`, then redeploy m4 only.
3. Verify: `iam_review.py` no longer shows the finding; `new_stream_check.sh` shows a new log stream with lines in it.
4. Run `cost_check.py` and copy the cost template to `m9-cost-review-<you>.md`. For each `WATCH` line, look up the current AWS pricing page, write the date and the price, and decide whether to change the setting or keep it.

**Stretch:** Find the widest statement in the decider's IAM role. Try to narrow it. Run the 8 cancellations to prove they still work after the change.

---

## Slide 34 - Lab 4: Step-by-Step Playbook

**Step 1 — List all roles and copy the review template:**
```bash
python3 day9/scripts/iam_review.py
cp day9/reviews/m9-iam-review.template.md day9/reviews/m9-iam-review-$L.md
```
**Expected:** A list of roles from m4, m5, m8 with `FINDING` lines for anything too broad.

**Step 2 — Edit `day4/template.yaml`, then redeploy m4:**
```bash
(cd day4 && sam build && sam deploy --stack-name $S4 $F \
  --parameter-overrides LearnerId=$L)
```
**Expected:** `Successfully created/updated stack - accelya-m4-<id>` — only the IAM role changed.

**Step 3 — Prove the fix:**
```bash
python3 day9/scripts/iam_review.py | grep -A3 ProcessorRole
bash day9/scripts/new_stream_check.sh
```
**Expected:** No `FINDING` for ProcessorRole. New log stream created after the fix, with `file.received` in it.

**Step 4 — Cost review:**
```bash
python3 day9/scripts/cost_check.py
cp day9/reviews/m9-cost-review.template.md day9/reviews/m9-cost-review-$L.md
```
**Expected:** `N WATCH line(s)` — open the template, decide each one with a fact.

**Step 5 — Push everything:**
```bash
git add day4/template.yaml day9/reviews
git commit -m "m9 lab4: $L iam + cost" && git push
```
**Expected:** Both review files and the template fix on your branch.

---

## Slide 35 - Review: Five Anti-Patterns

Five mistakes to look for when reviewing a neighbour's work:

**Anti-pattern 1 — Alarming on everything**
Someone sets `Errors > 0` on every Lambda function and routes all of them to page at 3am. Result: on-call learns to ignore the alarms because they fire for every cold start, every transient blip. Fix: page only on customer impact. Queue age and DLQ count affect customers. A single Lambda error that resolved itself does not. Count alarms → ops inbox, not a 3am page.

**Anti-pattern 2 — Zero errors means healthy**
The decider Lambda shows `Errors: 0`, so someone concludes "the decider is fine." Wrong — per-record failures with `ReportBatchItemFailures` don't count as Lambda errors. The decider can be retrying one stuck record hundreds of times and `Errors` stays at 0. The correct signal is queue oldest message age rising.

**Anti-pattern 3 — A ratio alarm with no volume guard**
Error rate = `failed / total`. If total = 1 and failed = 1, that's 100%. One cold SageMaker call during a low-traffic period pages everyone. Fix: `IF(total >= 10, failed/total, 0)` — below 10 calls, treat the rate as 0 and don't alarm.

**Anti-pattern 4 — Fixing before you know**
An alarm fires. Someone immediately redeploys everything, "just to be safe." The problem: a redeploy undoes any configuration changes that might have caused the issue (configuration drift). Now you can't tell what broke. Fix: boundary and evidence first. Write the note. Then fix.

**Anti-pattern 5 — `*` because it works**
Every Lambda gets `AWSLambdaBasicExecutionRole`, giving `logs:*` on `*`. It works. It's also wrong. Fix: each function's role allows only the specific log actions on its own log group ARN. When `*` is genuinely the only option (like `ecr:GetAuthorizationToken`), say so in the IAM review.

---

## Slide 36 - Review: Before You Leave the Room

Final checklist before the sandbox is closed:

- Lab 1: seven alarm thresholds with facts, pushed
- Lab 2: `6/6` dashboard, `4/4` alarms, m9 deployed, one round traced
- Lab 3: incident note pushed before reveal, estate restored and recovered
- Lab 4: IAM fix deployed and proven, every cost line decided
- Lab 5: neighbour's work reviewed, cleanup run, sandbox ended

**Run the final checks:**
```bash
cp day9/reviews/m9-review.template.md day9/reviews/m9-review-$L.md
python3 day9/tests/run_tests.py <neighbour's template>   # review their template
git add day9/reviews && git commit -m "m9 lab5: $L review" && git push
```

**Clean up all four stacks:**
```bash
bash day9/scripts/cleanup_day9.sh $L
```
This deletes the stacks in the right order: m9 first (it reads the other stacks by name), then m4, m5, and m8 in parallel. The whole cleanup takes about 4 minutes. At the end, a "left-overs check" lists anything not deleted — it should print nothing.

```bash
git checkout -- day4 day5 day8   # restore files to the original given versions
git status                        # should show nothing unpushed
```

---

## Slide 37 - Day 9 → Day 10

**Next: The Capstone — booking to settlement, traced and replayed (Friday 4 Dec)**

Day 10 is the final module. You don't build any new services — you connect everything you built in Modules 4–8 into one complete pipeline and prove it works end to end.

**Three parts:**

**Integrate and trace**
One PNR goes all the way: booking event arrives → batch system validates the ticket → cancellation flows through the real-time pipeline → AI model decides the refund → reconciliation query shows the final outcome. Traced in CloudWatch using `correlation_id` only — no hardcoded names.

**Reconcile and replay**
Run the Module 5 reconciliation SQL queries over the full dataset. Then replay archived events through the system again. Because all consumers are idempotent (processing the same event twice gives the same result), the output data and file hashes should be identical to the first run.

**Present and review**
5-minute walkthrough per pair: show the trace, show the reconciliation, show the alarms. Peer review and trainer critique. Within 48 hours: a take-home readiness checklist.

**What to bring forward:** `deploy_estate.sh`, your m9 template (the dashboard and alarms), the saved Logs Insights queries, your incident note, and your IAM and cost review notes.

---

## Slide 38 - Day 9: Wrapped

**What you accomplished today:**

**You Watched:** One dashboard across all three systems. Seven alarms where every threshold number has a reason behind it — not a guess, not a blog post number.

**You Debugged:** A hidden fault found using only metrics and logs. You named the boundary (the specific broken arrow) and wrote the evidence before anyone revealed the answer. That's what it means to run a system that's observable.

**You Locked and Costed:** Every IAM role reviewed. One managed policy replaced with two scoped actions on one log group. Every cost driver in the estate decided — kept or changed, each with a fact.

**The core lesson of Day 9:**
_"Run it like someone else is on call."_
If your system breaks at 3am and you're not available, can someone else find the problem from logs and metrics alone? After today: yes.

**Next:** Day 10 — Capstone: integrate, trace, reconcile, replay · Fri 4 Dec 09:30

---

## Key Terms Glossary

| Term | Simple explanation |
|------|--------------------|
| **Estate** | All the AWS resources (stacks, Lambdas, queues, buckets) you manage as one unit |
| **Observable** | A system where you can understand what's happening inside just from the data it produces |
| **Metric** | A number recorded once per minute — tells you "how many" or "how often" |
| **Log** | A JSON record written when something happens — tells you "which one" and "why" |
| **Event** | An instant notification pushed by AWS when something changes state |
| **EMF** | Embedded Metrics Format — embeds a custom metric inside a log line; no extra API call needed |
| **Custom metric** | A metric you define and publish yourself, not provided automatically by AWS |
| **Dashboard** | A single screen showing multiple metric graphs and log widgets together |
| **Alarm** | A rule that watches one metric and sends a notification when it crosses a threshold |
| **Threshold** | The number an alarm compares against — should always come from a measured fact |
| **Evaluation period** | How many consecutive data points must cross the threshold before the alarm fires |
| **Missing data treatment** | What an alarm does when no data exists: `notBreaching` (assume OK) or `breaching` (assume problem) |
| **Volume guard** | `IF(total >= 10, ratio, 0)` — prevents ratio alarms from firing during low traffic |
| **OKActions** | Alarm setting: also notify when the alarm recovers, not just when it fires |
| **Ops inbox** | An SQS queue where ALL alarm notifications and container failures land — one place to check |
| **SNS topic** | Simple Notification Service — a hub that receives one message and fans it out to many subscribers |
| **EventBridge** | AWS event bus — routes state-change events from AWS services to targets based on rules |
| **ECS Task State Change** | EventBridge event published whenever a Fargate container task changes state |
| **`anything-but: 0`** | EventBridge pattern that matches any exit code except 0 (i.e., matches failures only) |
| **`TriggeredRules`** | Metric that counts how many times an EventBridge rule was matched |
| **Blind spot** | What an alarm CAN'T detect — always document this next to each alarm |
| **`ReportBatchItemFailures`** | Lambda feature where individual failed SQS records are retried without the whole invocation failing |
| **`AsyncEventsDropped`** | Metric for async Lambda invocations dropped because concurrency = 0 |
| **`ApproximateAgeOfOldestMessage`** | SQS metric: how old the oldest unprocessed message is — key indicator of a stuck queue |
| **Visibility timeout** | How long SQS hides a message after delivery so it isn't processed twice simultaneously |
| **Poison pill** | A message that will always fail — no retry will fix it; must be manually handled |
| **`maxReceiveCount`** | How many times SQS retries a message before sending it to the DLQ |
| **Redrive** | Moving messages from the DLQ back to the source queue to retry after fixing the problem |
| **Logs Insights** | CloudWatch query tool for searching JSON logs with SQL-like syntax across multiple log groups |
| **Correlation ID** | A unique ID attached to every log line from one request so you can trace it across systems |
| **Sealed fault** | A hidden problem injected by the trainer — you must find it from telemetry only |
| **Boundary** | The arrow between two services (e.g., `decider → SageMaker endpoint`) — the unit of fault analysis |
| **Telemetry** | Metrics, logs, and events together — all the data your system emits about itself |
| **Configuration drift** | When someone changes AWS settings in the console (not via code), causing mismatch with the template |
| **Least privilege** | Only grant the exact permissions needed — no wildcard actions, no wildcard resources |
| **Managed policy** | Pre-made AWS IAM policy (like `AWSLambdaBasicExecutionRole`) — broad, AWS-controlled |
| **Inline policy** | Custom IAM policy you write yourself — specific, scoped to your resources |
| **`AWSLambdaBasicExecutionRole`** | AWS managed policy for Lambda logging — grants `logs:*` on `*` (too broad) |
| **`!GetAtt ProcessorLogGroup.Arn`** | CloudFormation syntax to get the exact ARN of a specific log group created in the same template |
| **Permissions boundary** | An IAM feature that caps the maximum permissions any role can ever be granted in an account |
| **`!Sub`** | CloudFormation syntax that replaces `${Variable}` with its value at deploy time |
| **Cost driver** | The one setting that most affects a service's monthly bill |
| **`WATCH` line** | A `cost_check.py` finding meaning: this setting is risky or unexpected — make a decision |
| **EMF dimension** | A label attached to a custom metric (like `recommendation=APPROVE`). Never use unique IDs as dimensions. |
| **Redeploy** | Running `sam deploy` again to update an existing stack — only changed resources are updated |
| **`purge`** | Deleting ALL messages from an SQS queue at once — dangerous, never use it |
| **Disposition** | A written decision about what to do with a failed message in a queue |
| **Idempotent** | Processing the same input twice produces the same result — safe to replay |
