# Accelya - Agentic Development using AWS (Nov-Dec 2026)

Course repository for the 10 half-day programme delivered by Jai Singh for Accelya Kale.
Region `us-east-1` (Pluralsight sandbox). Synthetic airline data only - no real customer data, ever.

## Day 1 in one screen

```bash
aws configure --profile accelya-ai              # AWS AI cloud sandbox (Bedrock) - Lab 1
aws configure --profile accelya                 # standard AWS sandbox - Labs 2-3
git clone https://github.com/jaisingh-builds/accelya-agentic-dev-nov26.git
cd accelya-agentic-dev-nov26
source day1/scripts/env.sh <your-id>          # sets L, F, B, LG
git checkout -b day1-$L
bash day1/scripts/verify_setup.sh              # all PASS before Lab 1

# Lab 1 - prompt -> two architectures (Bedrock)
python3 day1/scripts/arch_options.py --learner $L      # uses profile accelya-ai

# Lab 2 - change the handler, test, then deploy S3 -> Lambda -> CloudWatch
python3 day1/tests/test_ingest.py              # 4 PASS before you deploy
cd day1 && sam build
sam deploy --stack-name accelya-m1-$L $F --parameter-overrides LearnerId=$L
```

Full steps: see the Day 1 slides (Lab 1-3 playbooks).

## Day 2 in one screen

```bash
# fresh laptop? clone, then create the venv once
git clone https://github.com/jaisingh-builds/accelya-agentic-dev-nov26.git && cd accelya-agentic-dev-nov26
python3 -m venv .venv && source .venv/bin/activate          # Windows Git Bash: source .venv/Scripts/activate
python3 -m pip install -U -r requirements.txt

# every day
source .venv/bin/activate
source day1/scripts/env.sh <your-id>                         # sets L
git checkout main && git pull && git checkout -b day2-$L     # fresh branch from the latest main

# Lab 1 needs the AWS AI cloud sandbox keys in profile accelya-ai
aws configure --profile accelya-ai                           # + aws configure set aws_session_token <TOKEN> --profile accelya-ai if shown
python3 day1/scripts/arch_options.py --learner $L --profile accelya-ai --options 3 \
    --prompt day2/prompts/m2-arch-variants.md --out-dir day2/outputs

# Lab 1 fallback (Bedrock failed or gave < 3 options): score day2/samples/m2-arch-variants-sample.md

# Labs 2-3 run locally. The weak demo uses a stub AWS client; the harness runs each handler in a
# separate process with an empty HOME, no AWS credentials and Python socket calls blocked.
python3 day2/demo/weak_cancellation.py
python3 day2/tests/run_and_check.py                          # build day2/src/cancellation/handler.py until 6/6
python3 day2/tests/run_and_check.py -v                       # same, plus every non-conformant log record
python3 day2/tests/test_checker.py                           # proves the log checker catches hidden payloads
```

## Day 3 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day3-$L

# Every Day 3 command, in lab order: day3/LABS.md
# Lab 1 - raw zone + S3 trigger (STANDARD sandbox, profile accelya): redeploy the Day 1 stack
export AWS_PROFILE=accelya && aws sts get-caller-identity --query Account --output text   # the sandbox account?
(cd day1 && sam build && sam deploy --stack-name accelya-m1-$L $F --parameter-overrides LearnerId=$L)
# land (d3-001), bucket root (d3-002), replay one event (duplicate), resend (d3-003): see day3/LABS.md
bash day1/scripts/cleanup_day1.sh $L                          # before you switch sandboxes

# Labs 2-3 - design the rules on paper, then as data, and classify (local, no AWS)
cp day3/design/validation-rules.template.md day3/design/validation-rules-$L.md
cp day3/rules/validation_rules.template.json day3/rules/validation_rules.json
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv --check
python3 day3/scripts/classify.py day3/data/ticket_issue_AI_2026-11-25.csv --zones day3/outputs/zones
python3 day3/tests/test_classify.py                           # proves the classifier itself

# Lab 4 - BRD with Bedrock (AI sandbox, profile accelya-ai), then HITL review and draft 2
python3 day3/scripts/draft_brd.py --learner $L --profile accelya-ai
python3 day3/scripts/draft_brd.py --learner $L --profile accelya-ai --draft 2      # after pasting revision notes under ## REVISION
# Lab 4 fallback: day3/samples/m3-brd-sample-v1.md and -v2.md (real rehearsal drafts)
```

## Day 4 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day4-$L
pip install -q -r requirements.txt                            # adds aws-lambda-powertools 3.41.0 (same as the Lambda layer)

# Every Day 4 command, in lab order: day4/LABS.md
python3 day4/tests/run_tests.py                               # the scoreboard: 0/23 -> 17/23 (Lab 2) -> 23/23 (Lab 3)
git show day3-$L:day3/rules/validation_rules.json > day4/src/processor/rules/validation_rules.json  # Lab 1: your Day 3 rules ship with the Lambda (they live on day3-$L, not main)
python3 day4/scripts/check_structure.py                       # coding standards: 13/13
# Labs 2-3: build service.py, then handler.py, with day4/prompts/m4-processor-prompt.md

# Lab 4 - deploy (STANDARD sandbox), land the file, verify, set retention, clean up
export AWS_PROFILE=accelya && source day4/scripts/env.sh $L   # sets S, B, FN, LG, Q
(cd day4 && sam build && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L)
bash day4/scripts/cleanup_day4.sh $L
```

All data in this repo is synthetic. Never paste real customer data into prompts, logs or reviews.


## Day 5 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day5-$L
pip install -q -r requirements.txt                            # adds pyarrow 21.0.0 (same as the container image)

# Every Day 5 command, in lab order: day5/LABS.md
python3 day5/tests/run_tests.py                               # job tests 9/9, Dockerfile 0/8 -> 8/8 after Lab 2
export AWS_PROFILE=accelya && source day5/scripts/env.sh $L   # sets S, B, REPO, IMG, CL, TD, LG, WG, GDB (+ SUBNET, SG after deploy)
(cd day5 && sam deploy --template-file template.yaml --stack-name $S $F --parameter-overrides LearnerId=$L GlueDatabase=$GDB)
python3 day5/scripts/check_recon.py                           # Lab 4: reconciliation 2/2
bash day5/scripts/cleanup_day5.sh $L
```

## Day 6 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day6-$L
pip install -q -r requirements.txt                            # adds fastjsonschema 2.21.2

# Every Day 6 command, in lab order: day6/LABS.md
python3 day6/tests/run_tests.py                               # consumer 0/14, schema 8/30 -> 14/14 and 30/30 after Labs 2-3
export AWS_PROFILE=accelya && source day6/scripts/env.sh $L   # sets S (+ API, KEY, Q, DLQ, SQ, SDLQ, SFIFO, B, FN after deploy)
(cd day6 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L)
python3 day6/scripts/publish_events.py --run $L-d6-001        # events through the API (hop 1)
bash day6/scripts/cleanup_day6.sh $L
```

## Day 7 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day7-$L

# Every Day 7 command, in lab order: day7/LABS.md
python3 day7/tests/run_tests.py                               # decide 0/24, decider 0/18 -> 24/24 and 18/18 after Labs 2-3
export AWS_PROFILE=accelya && source day7/scripts/env.sh $L   # sets S (+ API, KEY, Q, DLQ, INBOX, OPS, IDEM, TICKETS, B, FN, ALARM)
(cd day7 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD))
python3 day7/scripts/publish_events.py --run $L-d7-001        # 13 stories, each with a known outcome
python3 day7/scripts/trail.py <correlation_id>                # Lab 4: the dead-letter trail from Logs Insights
bash day7/scripts/cleanup_day7.sh $L
```

The logging contract is now **v1.2**: `code_version` (the deployed commit) is allowed, and the decider puts it on every line.

## Day 8 in one screen

```bash
source .venv/bin/activate && source day1/scripts/env.sh <your-id>
git checkout main && git pull && git checkout -b day8-$L

# Every Day 8 command, in lab order: day8/LABS.md
python3 day8/tests/run_tests.py                               # decide 24/24 (given), risk 0/23, decider 9/35 -> 23/23 and 35/35 after Labs 3-4
export AWS_PROFILE=accelya && source day8/scripts/env.sh $L   # sets S (+ API, KEY, Q, INBOX, B, FN, EP, MV)
(cd day8 && python3 scripts/render_template.py && sam build -t template.rendered.yaml && sam deploy --stack-name $S $F --parameter-overrides LearnerId=$L CodeVersion=$(git rev-parse --short HEAD))
python3 day8/scripts/publish_model.py                         # Lab 2: the model artefact, once per version
#   then deploy again with ModelVersion=refund-risk-v1 added to --parameter-overrides: the SageMaker Serverless endpoint
python3 day8/scripts/publish_events.py --run $L-d8-001        # 7 stories: scored, held, rules-only, a replay
bash day8/scripts/cleanup_day8.sh $L                          # deletes the endpoint too (the sandbox allows one)
```

The logging contract is now **v1.3**: `model_version`, `recommendation`, `inference_ms` and one Embedded Metric Format block (`_aws`)
are allowed, so the per-recommendation metric comes from the log line itself.

## Layout

| Path | What |
|---|---|
| `AGENTS.md` | Context every AI assistant must read first |
| `docs/service-boundary-6q.md` | The six questions for every service hop |
| `docs/HITL_REVIEW_TEMPLATE.md` | Human review checklist - required before merge |
| `docs/LOGGING_CONTRACT.md` | The logging standard every artefact is reviewed against (from Day 2) |
| `docs/REFERENCE_ARCHITECTURE.md` | The agreed refund-pipeline architecture (Day 2) that Modules 6–10 build on; diagram in `docs/reference-architecture.png` |
| `glossary/airline.md` | Airline vocabulary |
| `day1/` … `day8/` | Per-module code, data, prompts, scripts, tests |
| `slides/` | Day slides (pptx + pdf) |

## Rules of the road
- Work on your own branch `dayN-<your-id>`. Push your branch; open a PR into `main` only when asked.
- Never commit AWS keys, `.aws/` files or `.env` files.
- Run `bash day1/scripts/cleanup_day1.sh <your-id>` before you leave.
