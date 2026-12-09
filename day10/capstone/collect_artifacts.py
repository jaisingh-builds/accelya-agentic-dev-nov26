#!/usr/bin/env python3
"""Package the capstone evidence into the branch, so a reviewer can score it after the sandbox is gone.

    python3 day10/capstone/collect_artifacts.py --run <id>-d10-001 [--minutes 240]   # needs: source day10/scripts/env.sh <id>

Re-runs every evidence command against the LIVE estate and writes its exact output to
day10/capstone/artifacts/<run>/NN_<name>.txt, plus copies of the run record, the replay report(s) and the ticket-issue
file from day10/runs/ (git-ignored there). MANIFEST.json records, per file, the command, its exit code and OK / FAILED:
a step is OK only if its command exited 0, never because a file exists. Nothing secret is written: the API key is never
printed, account-specific values are only those the estate's own scripts print.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
PY = sys.executable
# The bash that runs the repo's scripts: on Windows a bare "bash" resolves to WSL's System32\bash.exe first, which
# breaks on the scripts' CRLF endings yet can exit 0. Use the one on PATH (Git Bash), by full path.
BASH = shutil.which("bash") or "bash"
PIPE = "pipe"                                   # marker: run cmd[1] | cmd[2] in Python (no shell quoting of paths)
# Review-inbox evidence WITHOUT consuming it: day8/scripts/inbox.py deletes what it prints, so a second collection
# (or the reviewer) would see nothing. Read-only instead: the subscription's filter policy + the queue's own metrics.
INBOX_EVIDENCE = r'''
import boto3, json, os, sys, datetime as dt
minutes = int(sys.argv[1]); url = os.environ["INBOX"]; name = url.rsplit("/", 1)[-1]
sns, sqs, cw = boto3.client("sns"), boto3.client("sqs"), boto3.client("cloudwatch")
arn = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
topic = os.environ["TOPIC"].replace("ops-alerts", "refund-notifications")
for s in sns.list_subscriptions_by_topic(TopicArn=topic)["Subscriptions"]:
    if s["Endpoint"] == arn:
        fp = sns.get_subscription_attributes(SubscriptionArn=s["SubscriptionArn"])["Attributes"].get("FilterPolicy")
        print(f"subscription  {topic.rsplit(':', 1)[-1]} -> {name}  filter {fp}")
end = dt.datetime.now(dt.timezone.utc); start = end - dt.timedelta(minutes=minutes)
def total(ns, metric, dim, val):
    pts = cw.get_metric_statistics(Namespace=ns, MetricName=metric, Dimensions=[{"Name": dim, "Value": val}],
                                   StartTime=start, EndTime=end, Period=300, Statistics=["Sum"])["Datapoints"]
    return int(sum(p["Sum"] for p in pts)), sorted((p["Timestamp"].astimezone(dt.timezone.utc).strftime("%H:%M"), int(p["Sum"])) for p in pts if p["Sum"])
for ns, metric, dim, val in [("AWS/SNS", "NumberOfMessagesPublished", "TopicName", topic.rsplit(":", 1)[-1]),
                             ("AWS/SQS", "NumberOfMessagesSent", "QueueName", name),
                             ("AWS/SQS", "NumberOfMessagesDeleted", "QueueName", name)]:
    n, when = total(ns, metric, dim, val)
    print(f"{metric:<26} {val:<44} {n:>3} in the last {minutes} min  (UTC 5-min buckets: {when})")
a = sqs.get_queue_attributes(QueueUrl=url, AttributeNames=["ApproximateNumberOfMessages"])["Attributes"]
print(f"now on {name}: {a['ApproximateNumberOfMessages']} visible  (inbox.py deletes what it prints)")
'''


def steps(run, minutes, pnr_review, pnr_scored, replay_cids):
    sql = ROOT / "day10" / "capstone" / "sql"
    s = [("01_env", [BASH, "-c", "source day10/scripts/env.sh \"$L\""]),
         ("02_alarms", [PY, "day9/scripts/alarms.py"]),
         ("03_trace_run", [PY, "day9/scripts/insights.py", "trace", str(minutes), "--run", run]),
         (f"04_trace_pnr_{pnr_review}", [PY, "day9/scripts/insights.py", "trace", str(minutes), "--run", f"{run}-{pnr_review}"]),
         (f"05_trace_pnr_{pnr_scored}", [PY, "day9/scripts/insights.py", "trace", str(minutes), "--run", f"{run}-{pnr_scored}"])]
    for i, cid in enumerate(replay_cids):
        s.append((f"06_trace_replay_{cid.rsplit('-', 1)[-1]}", [PY, "day9/scripts/insights.py", "trace", str(minutes), "--run", cid]))
    for n, f in [("07", "11_reconcile"), ("08", "12_over_refund"), ("09", "13_settlement"), ("10", "14_settlement_totals"),
                 ("11", "15_open_reviews")]:
        s.append((f"{n}_q{f}", [PY, "day10/scripts/athena10.py", str(sql / f"{f}.sql"), "--run", run]))
    s += [("12_queues_dlq", [BASH, "day9/scripts/queues.sh"]),
          ("13_review_inbox", [PY, "-c", INBOX_EVIDENCE, str(minutes)]),
          ("14_determinism", [PY, "day10/tests/run_tests.py"]),
          ("15_golden_day8", [PY, "day8/tests/run_tests.py"]),
          ("16_decider_logs_contract", [PIPE, [PY, "day8/scripts/lambda_logs.py", str(minutes)],
                                        [PY, "day2/scripts/check_logs.py", "-"]])]
    return s


def execute(cmd, env):
    """(returncode, stdout, stderr, shown). A pipe step fails if either side fails; a bash step fails on stderr."""
    if cmd[0] == PIPE:
        first = subprocess.run(cmd[1], capture_output=True, text=True, cwd=ROOT, env=env)
        second = subprocess.run(cmd[2], input=first.stdout, capture_output=True, text=True, cwd=ROOT, env=env)
        shown = f"{_show(cmd[1])} | {_show(cmd[2])}"
        return (first.returncode or second.returncode), second.stdout, first.stderr + second.stderr, shown
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT, env=env)
    code = r.returncode
    if cmd[0] == BASH and code == 0 and r.stderr.strip():
        code = 1                                 # bash scripts here never write to stderr when they work
    return code, r.stdout, r.stderr, _show(cmd)


def _show(cmd):
    return " ".join("python3" if c == PY else "bash" if c == BASH else
                    "<inline: review-inbox evidence, see collect_artifacts.py INBOX_EVIDENCE>" if c == INBOX_EVIDENCE else c
                    for c in cmd)


def main():
    ap = argparse.ArgumentParser(description="Package the Day 10 capstone evidence into the branch")
    ap.add_argument("--run", required=True)
    ap.add_argument("--minutes", type=int, default=240, help="look-back for the CloudWatch traces (default 240)")
    a = ap.parse_args()
    if not os.environ.get("L") or not os.environ.get("B"):
        print("not set: source day10/scripts/env.sh <your-id>"); return 2
    record = json.loads((RUNS / f"{a.run}.json").read_text())
    review = next(t["pnr"] for t in record["tickets"] if t["expect_decision"] == "MANUAL_REVIEW")
    scored = next(t["pnr"] for t in record["tickets"] if t["expect_decision"] == "APPROVE")
    replays = sorted(RUNS.glob(f"{a.run}-replay-*.json"))
    replay_cids = [json.loads(p.read_text())["correlation_prefix"].rstrip("-") for p in replays]

    out = ROOT / "day10" / "capstone" / "artifacts" / a.run
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"run_id": a.run, "collected_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "git_commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                             cwd=ROOT).stdout.strip(),
                "pnr_traced": review, "files": {}}
    env = dict(os.environ, PYTHONUTF8="1")
    for name, cmd in steps(a.run, a.minutes, review, scored, replay_cids):
        code, stdout, stderr, shown = execute(cmd, env)
        text = f"$ {shown.replace(str(ROOT) + os.sep, '').replace(str(ROOT) + '/', '')}\n" + stdout + \
            (("\n--- stderr ---\n" + stderr) if stderr.strip() else "") + f"\n[exit {code}]\n"
        (out / f"{name}.txt").write_text(text, encoding="utf-8")
        status = "OK" if code == 0 else "FAILED"
        manifest["files"][f"{name}.txt"] = {"status": status, "exit": code}
        print(f"  {status:<6} {name}.txt")
    for src in [RUNS / f"{a.run}.json", *replays, *RUNS.glob(f"ticket_issue_*_{a.run}.csv")]:
        shutil.copy2(src, out / src.name)
        manifest["files"][src.name] = {"status": "COPIED", "from": f"day10/runs/{src.name}"}
        print(f"  COPIED {src.name}")
    failed = [k for k, v in manifest["files"].items() if v["status"] == "FAILED"]
    manifest["summary"] = "ALL OK" if not failed else f"{len(failed)} FAILED: " + ", ".join(failed)
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(f"{manifest['summary']}  ->  {out.relative_to(ROOT).as_posix()}/MANIFEST.json")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
