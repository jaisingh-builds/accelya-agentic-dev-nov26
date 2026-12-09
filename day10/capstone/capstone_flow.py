#!/usr/bin/env python3
"""Lab 1 (R1): run the capstone flow end to end for ONE run id.

    python3 day10/capstone/capstone_flow.py --run $L-d10-001            # the whole flow
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run  # step 1 only: build + validate the CSV locally

Steps (day10/LABS.md, Lab 1):
  1  booking -> ticket issue   6 AI bookings from day8/src/decider/ref/bookings.json -> ticket_issue_AI_<today>_<run>.csv,
                               checked against day4's validation_rules.json BEFORE upload (one high-value BUSINESS fare
                               gives a MANUAL_REVIEW R-HIGHVALUE to follow)
  2  Module 4                  s3://$B4/raw/<file>, metadata correlation-id=<run>-batch; wait for its manifest
  3  wire 4 -> 5               copy validated/business_date=<today>/<file> from $B4 to the same key in $B5
  4  Module 5                  ECS run-task (Fargate) of $TD5 on $CL5, CORRELATION_ID=<run>-job; wait STOPPED, exit 0
  5  warm the model            day8/scripts/invoke_model.py --warm
  6  Modules 6-8               POST one cancellation per ticket to $API, X-Correlation-Id=<run>-<PNR>

Writes day10/runs/<run>.json (git-ignored): the tickets, event ids and HTTP codes, which Labs 2 and 3 use.
Prints identifiers and counts only: no fare amounts, no passenger data.
Exit 0 = every step done; 1 = a step failed (the step and the reason are printed); 2 = environment not set.
"""
import argparse
import csv
import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
from validator import classify, load_ref, load_rules  # noqa: E402

BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
RULES = ROOT / "day4/src/processor/rules/validation_rules.json"
REF_DIR = ROOT / "day4/src/processor/rules/ref"
RUNS = ROOT / "day10" / "runs"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
           "agency_iata"]
BUSINESS = set("JCD")
AGENCY_IATA = "14300011"          # synthetic 8-digit agency number for the whole run
AIRLINE = "AI"
COUNT = 6


class StepFailed(Exception):
    pass


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print(f"not set: {' '.join(missing)}  ->  source day10/scripts/env.sh <your-id>")
        sys.exit(2)
    return [os.environ[n] for n in names]


# ---------- step 1: booking -> ticket issue ----------
def used_tickets(table):
    """Tickets already in the decider's ticket-state table: a new run never collides with an earlier one."""
    if not table:
        return set()
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def passes_rules(ticket, today):
    """Would this booking's ticket-issue row validate on its own? (some bookings carry a class AI doesn't publish)"""
    rows, _ = build_csv([ticket], today)
    try:
        validate_locally(rows, today)
        return True
    except StepFailed:
        return False


def pick_tickets(today, used):
    """6 AI tickets, distinct PNRs (one trace per PNR), journey still ahead, each row valid; one high-value BUSINESS."""
    threshold = Decimal(POLICY["high_value_threshold"]["INR"])
    cands = sorted(t for t, b in BOOKINGS.items()
                   if b["airline_code"] == AIRLINE and t not in used and b["journey_date"] > today.isoformat()
                   and passes_rules(t, today))
    high = [t for t in cands if BOOKINGS[t]["fare_class"] in BUSINESS and Decimal(BOOKINGS[t]["fare_amount"]) >= threshold]
    if not high:
        raise StepFailed("step 1: no unused high-value AI BUSINESS booking left")
    chosen, pnrs = [high[0]], {BOOKINGS[high[0]]["pnr"]}
    for t in cands:
        if len(chosen) == COUNT:
            break
        b = BOOKINGS[t]
        if t in chosen or b["pnr"] in pnrs or t in high:
            continue
        chosen.append(t)
        pnrs.add(b["pnr"])
    if len(chosen) < COUNT:
        raise StepFailed(f"step 1: only {len(chosen)} unused AI bookings with distinct PNRs")
    return chosen


def build_csv(tickets, today):
    rows = []
    for t in tickets:
        b = BOOKINGS[t]
        rows.append({"pnr": b["pnr"], "ticket_number": t, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
                     "od_pair": b["od_pair"], "issue_date": today.isoformat(), "fare_amount": b["fare_amount"],
                     "currency": b["currency"], "agency_iata": AGENCY_IATA})
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return rows, buf.getvalue().encode("utf-8")


def validate_locally(rows, today):
    file_rules, rules, _ = load_rules(RULES)
    ref, _ = load_ref(REF_DIR)
    file_res, results = classify(today, COLUMNS, rows, file_rules, rules, ref)
    if file_res["route"] != "accepted":
        raise StepFailed(f"step 1: file would be quarantined ({file_res['rule']})")
    bad = [(r["line"], r["rule"]) for r in results if r["route"] not in ("validated", "flagged")]
    if bad:
        raise StepFailed(f"step 1: rows would not validate (line, rule): {bad}")
    return len(results)


# ---------- step 2: Module 4 ----------
def run_module4(s3, b4, name, body, run, today, timeout=180):
    s3.put_object(Bucket=b4, Key=f"raw/{name}", Body=body, ContentType="text/csv",
                  Metadata={"correlation-id": f"{run}-batch"})
    mkey = f"manifests/business_date={today.isoformat()}/{name}.manifest.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            manifest = json.loads(s3.get_object(Bucket=b4, Key=mkey)["Body"].read())
            break
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
            time.sleep(5)
    else:
        raise StepFailed(f"step 2: no manifest after {timeout}s: s3://{b4}/{mkey} (check DLQ4 and the m4 log group)")
    ok = manifest.get("file_route") == "accepted" and manifest.get("validated", 0) + manifest.get("flagged", 0) == COUNT
    if not ok:
        raise StepFailed(f"step 2: manifest says route={manifest.get('file_route')} validated={manifest.get('validated')} "
                         f"flagged={manifest.get('flagged')} quarantined={manifest.get('quarantined')}")
    return mkey, manifest


# ---------- step 3: wire 4 -> 5 ----------
def wire_4_to_5(s3, b4, b5, name, today):
    key = f"validated/business_date={today.isoformat()}/{name}"
    s3.copy_object(Bucket=b5, Key=key, CopySource={"Bucket": b4, "Key": key}, MetadataDirective="COPY")
    return key


# ---------- step 4: Module 5 ----------
def run_module5(cluster, taskdef, subnet, sg, run, timeout=900):
    ecs = boto3.client("ecs")
    resp = ecs.run_task(
        cluster=cluster, taskDefinition=taskdef, launchType="FARGATE", count=1,
        networkConfiguration={"awsvpcConfiguration": {"subnets": [subnet], "securityGroups": [sg], "assignPublicIp": "ENABLED"}},
        overrides={"containerOverrides": [{"name": "enrich", "environment": [{"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if resp.get("failures") or not resp.get("tasks"):
        raise StepFailed(f"step 4: run-task failed: {[f.get('reason') for f in resp.get('failures', [])]}")
    arn = resp["tasks"][0]["taskArn"]
    ecs.get_waiter("tasks_stopped").wait(cluster=cluster, tasks=[arn],
                                         WaiterConfig={"Delay": 10, "MaxAttempts": timeout // 10})
    task = ecs.describe_tasks(cluster=cluster, tasks=[arn])["tasks"][0]
    container = next(c for c in task["containers"] if c["name"] == "enrich")
    code = container.get("exitCode")
    if code != 0:
        raise StepFailed(f"step 4: task {arn.rsplit('/', 1)[-1]} stopped with exit {code} "
                         f"({task.get('stoppedReason', '?')}): python3 day5/scripts/task_logs.py")
    return arn.rsplit("/", 1)[-1]


# ---------- step 5: warm the model ----------
def warm_model():
    r = subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"], cwd=ROOT)
    if r.returncode != 0:
        raise StepFailed("step 5: invoke_model.py --warm failed (a cold endpoint gives R-NOMODEL)")


# ---------- step 6: Modules 6-8 ----------
def cancellation(ticket, run, now):
    b = BOOKINGS[ticket]
    return {"event_id": f"{run}-{ticket.replace('-', '')[3:]}", "event_type": "cancellation", "schema_version": "1.0",
            "pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "journey_date": b["journey_date"], "departure_status": "scheduled",
            "no_show_flag": False, "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (the correlation prefix)")
    ap.add_argument("--dry-run", action="store_true", help="step 1 only: build and validate the CSV, upload nothing")
    a = ap.parse_args()
    now = datetime.now(timezone.utc)
    today = now.date()
    name = f"ticket_issue_{AIRLINE}_{today.isoformat()}_{a.run}.csv"
    record = {"run": a.run, "file": name, "business_date": today.isoformat(), "steps": {}}

    try:
        used = set() if a.dry_run else used_tickets(os.environ.get("TICKETS"))
        tickets = pick_tickets(today, used)
        rows, body = build_csv(tickets, today)
        n = validate_locally(rows, today)
        print(f"1  ticket issue   {name}: {n} rows pass validation_rules.json locally")
        for t in tickets:
            b = BOOKINGS[t]
            print(f"     {b['pnr']}  {t}  class {b['fare_class']}  {b['od_pair']}  journey {b['journey_date']}")
        if a.dry_run:
            return 0

        b4, b5, cl5, td5, sub5, sg5, api, key = need("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY")
        s3 = boto3.client("s3")
        mkey, manifest = run_module4(s3, b4, name, body, a.run, today)
        record["steps"]["m4"] = {"manifest": mkey, "validated": manifest["validated"], "flagged": manifest["flagged"]}
        print(f"2  module 4       manifest s3://{b4}/{mkey}  validated={manifest['validated']} flagged={manifest['flagged']}")

        vkey = wire_4_to_5(s3, b4, b5, name, today)
        record["steps"]["wire"] = vkey
        print(f"3  wire 4 -> 5    s3://{b5}/{vkey}")

        task = run_module5(cl5, td5, sub5, sg5, a.run)
        record["steps"]["m5"] = {"task": task, "correlation_id": f"{a.run}-job"}
        print(f"4  module 5       task {task} STOPPED exit 0  (correlation {a.run}-job)")

        print("5  warm model")
        warm_model()

        sent = []
        for t in tickets:
            ev = cancellation(t, a.run, datetime.now(timezone.utc))
            cid = f"{a.run}-{ev['pnr']}"
            code = post(api, key, cid, ev)
            sent.append({"event_id": ev["event_id"], "pnr": ev["pnr"], "ticket_number": t, "correlation_id": cid,
                         "http": code})
            print(f"6  cancellation   {ev['event_id']}  {cid}  HTTP {code}")
        record["sent"] = sent
        bad = [s for s in sent if s["http"] not in (200, 202)]
        if bad:
            raise StepFailed(f"step 6: {len(bad)} POSTs not accepted: {[(s['event_id'], s['http']) for s in bad]}")
    except StepFailed as e:
        print(f"FAILED  {e}")
        record["failed"] = str(e)
        return 1
    except ClientError as e:
        print(f"FAILED  AWS {e.response['Error']['Code']} in {e.operation_name}")
        record["failed"] = e.response["Error"]["Code"]
        return 1
    finally:
        if not a.dry_run:
            RUNS.mkdir(exist_ok=True)
            (RUNS / f"{a.run}.json").write_text(json.dumps(record, indent=1) + "\n")

    print(f"run {a.run}: {len(sent)} cancellations accepted  ->  day10/runs/{a.run}.json")
    print(f"next: python3 day9/scripts/insights.py trace 30 --run {a.run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
