#!/usr/bin/env python3
"""Capstone R1: one run, ticket issue to cancellation decision, under one run id.

    python3 day10/capstone/capstone_flow.py --run $L-d10-001             # the whole flow (source day10/scripts/env.sh $L first)
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run   # pick, write and validate locally, no AWS calls

Steps (day10/LABS.md, Lab 1):
  1 pick six AI bookings from the decider's own reference data      4 copy validated/ from the m4 to the m5 bucket
  2 write the Module 4 CSV and pre-check it with the Module 4 rules  5 ecs run-task (enrich), wait, exit code 0
  3 upload to raw/, wait for the manifest                            6 warm the model, then POST one cancellation per ticket

The six service-boundary questions for the hops this script adds (it is the client; AWS owns the rest):
  hop                    push/pull  sync/async  payload                role / actions                     failure                      correlation id
  flow -> s3(raw)        push       async*      CSV + metadata        user: s3:PutObject raw/*           stop, exit 1, nothing deployed  <run>-batch (object metadata)
  flow -> s3(validated)  push       sync        copy_object           user: s3:GetObject m4, PutObject m5  stop, exit 1                  same key and metadata
  flow -> ecs(enrich)    push       sync wait   run-task + override  user: ecs:RunTask, iam:PassRole        non-zero exit code stops it   <run>-job (CORRELATION_ID env)
  flow -> api(cancel.)   push       sync        cancellation-event v1 x-api-key; HTTP 2xx or stop+record    X-Correlation-Id: <run>-<PNR>
  (* S3 invokes the processor asynchronously; this script polls for the manifest it writes.)
"""
import argparse
import csv
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import boto3
from botocore.exceptions import ClientError, WaiterError

from capstone_common import FlowError, log, need

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DECIDER_REF = ROOT / "day8/src/decider/ref"
SCHEMA = ROOT / "day8/src/decider/schemas/cancellation-event.v1.json"
PROCESSOR = ROOT / "day4/src/processor"
RUNS = HERE / "runs"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency", "agency_iata"]
RUN_OK = re.compile(r"[A-Za-z0-9-]{1,40}")
MIN_DAYS_OUT = 7                      # departures at least a week away: a cancellation with real lead time
STORIES = (("highvalue", 1), ("flex", 3), ("saver", 2))   # six tickets: one MANUAL_REVIEW to follow, five auto-decided
AGENCY_IATA = "24924614"              # synthetic 8-digit agency number (rule R-09), same as the Day 3 fixtures
ENV = ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "TICKETS", "EP")


def money(value):
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def load_reference():
    """The decider's pinned reference data: the same bookings, refund rules and policy that decide the cancellations."""
    read = lambda name: json.loads((DECIDER_REF / name).read_text())          # noqa: E731
    return read("bookings.json")["bookings"], read("refund_rules.json"), read("policy.json")


def family_of(fare_class, rules):
    return next((f for f, classes in rules["fare_families"].items() if fare_class in classes), None)


def refund_of(booking, rules):
    """The decider's formula (decide.py): fare x refund_pct / 100, Decimal, ROUND_HALF_UP."""
    pct = next(r["refund_pct"] for r in rules["rules"] if r["id"] == f"R-{family_of(booking['fare_class'], rules)}")
    return money(Decimal(booking["fare_amount"]) * Decimal(pct) / Decimal(100))


def pick_bookings(bookings, rules, policy, run, today, used_tickets):
    """Six (story, ticket_number, booking): AI, INR, departing >= MIN_DAYS_OUT days away, a PNR that is one ticket only
    (so <run>-<PNR> names exactly one ticket), not already in the ticket-state table. Deterministic per run id."""
    threshold = Decimal(policy["high_value_threshold"]["INR"])
    pnrs = Counter(b["pnr"] for b in bookings.values())
    earliest = (today + timedelta(days=MIN_DAYS_OUT)).isoformat()
    pool = sorted((t, b) for t, b in bookings.items()
                  if b["airline_code"] == "AI" and b["currency"] == "INR" and b["journey_date"] >= earliest
                  and pnrs[b["pnr"]] == 1 and t not in used_tickets and family_of(b["fare_class"], rules))
    wanted = {"highvalue": lambda b: family_of(b["fare_class"], rules) == "BUSINESS" and refund_of(b, rules) >= threshold,
              "flex": lambda b: family_of(b["fare_class"], rules) == "FLEX" and refund_of(b, rules) < threshold,
              "saver": lambda b: family_of(b["fare_class"], rules) == "SAVER"}
    rnd, picks, taken = random.Random(run), [], set()
    for story, n in STORIES:
        candidates = [(t, b) for t, b in pool if wanted[story](b) and t not in taken]
        if len(candidates) < n:
            raise FlowError("flow->bookings", "no_booking_left")
        for t, b in rnd.sample(candidates, n):
            taken.add(t)
            picks.append((story, t, b))
    return picks


def build_rows(picks, today):
    return [{"pnr": b["pnr"], "ticket_number": t, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
             "od_pair": b["od_pair"], "issue_date": today.isoformat(), "fare_amount": b["fare_amount"],
             "currency": b["currency"], "agency_iata": AGENCY_IATA} for _, t, b in picks]


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    return path


def validate_locally(rows, file_date):
    """Pre-check with the Module 4 classifier and the rules file the deployed processor uses."""
    rules_path = PROCESSOR / "rules/validation_rules.json"
    if not rules_path.exists():
        print(f"missing {rules_path.relative_to(ROOT)}: run bash day9/scripts/deploy_estate.sh <id> (it copies the reviewed rules)", file=sys.stderr)
        raise FlowError("flow->validator", "rules_missing")
    sys.path.insert(0, str(PROCESSOR))
    from validator import classify, load_ref, load_rules              # noqa: PLC0415 (path set just above)
    file_rules, rules, _ = load_rules(rules_path)
    ref, _ = load_ref(PROCESSOR / "rules/ref")
    file_res, results = classify(file_date, COLUMNS, rows, file_rules, rules, ref)
    bad = [r["rule"] for r in results if r["route"] != "validated"]
    if file_res["route"] != "accepted" or bad:
        raise FlowError("flow->validator", "rows_not_valid")


def cancellation_event(ticket, booking, now):
    """cancellation-event v1.0 (day8/src/decider/schemas): the booking's own fare, no passenger fields."""
    return {"event_id": f"evt-{booking['pnr']}-d10", "event_type": "cancellation", "schema_version": "1.0",
            "pnr": booking["pnr"], "ticket_number": ticket, "airline_code": booking["airline_code"],
            "fare_class": booking["fare_class"], "od_pair": booking["od_pair"], "journey_date": booking["journey_date"],
            "departure_status": "scheduled", "no_show_flag": False, "fare_amount": booking["fare_amount"],
            "currency": booking["currency"], "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def check_schema(events):
    import fastjsonschema                                              # noqa: PLC0415 (pip install -r requirements.txt)
    validate = fastjsonschema.compile(json.loads(SCHEMA.read_text()))
    for ev in events:
        try:
            validate(ev)
        except fastjsonschema.JsonSchemaValueException:
            raise FlowError("flow->api(cancellations)", "event_schema_invalid") from None


def used_tickets(ddb, table):
    out, kw = set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def wait_manifest(s3, bucket, key, timeout=180):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
        time.sleep(5)
    raise FlowError("s3(raw)->lambda(processor)", "manifest_timeout")


def run_enrich(ecs, env, run):
    r = ecs.run_task(cluster=env["CL5"], taskDefinition=env["TD5"], launchType="FARGATE",
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [env["SUBNET5"]],
                                                                   "securityGroups": [env["SG5"]], "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures") or not r.get("tasks"):
        raise FlowError("flow->ecs(enrich)", "run_task_failed")
    arn = r["tasks"][0]["taskArn"]
    ecs.get_waiter("tasks_stopped").wait(cluster=env["CL5"], tasks=[arn], WaiterConfig={"Delay": 10, "MaxAttempts": 30})
    code = ecs.describe_tasks(cluster=env["CL5"], tasks=[arn])["tasks"][0]["containers"][0].get("exitCode")
    if code != 0:
        raise FlowError("flow->ecs(enrich)", f"exit_{code}")


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def flow(run, dry_run, env):
    started = time.monotonic()
    today = datetime.now(timezone.utc).date()
    bookings, rules, policy = load_reference()
    if not dry_run:
        need(*ENV)
    used = set() if dry_run else used_tickets(boto3.client("dynamodb"), env["TICKETS"])

    picks = pick_bookings(bookings, rules, policy, run, today, used)
    rows = build_rows(picks, today)
    name = f"ticket_issue_AI_{today.isoformat()}_{run}.csv"
    path = write_csv(RUNS / name, rows)
    validate_locally(rows, today)
    log("INFO", "csv.validated", run, record_count=len(rows), key=f"raw/{name}")
    check_schema([cancellation_event(t, b, datetime.now(timezone.utc)) for _, t, b in picks])
    if dry_run:
        log("INFO", "flow.dry_run", run, record_count=len(picks), duration_ms=round((time.monotonic() - started) * 1000, 1))
        return

    s3, ecs = boto3.client("s3"), boto3.client("ecs")
    raw_key = f"raw/{name}"
    day_key = f"business_date={today.isoformat()}/{name}"
    s3.put_object(Bucket=env["B4"], Key=raw_key, Body=path.read_bytes(), ContentType="text/csv",
                  Metadata={"correlation-id": f"{run}-batch"})
    log("INFO", "raw.uploaded", f"{run}-batch", boundary="flow->s3(raw)", bucket=env["B4"], key=raw_key, record_count=len(rows))

    manifest = wait_manifest(s3, env["B4"], f"manifests/{day_key}.manifest.json")
    ok = manifest.get("balanced") and not manifest.get("quarantined") and \
        manifest.get("validated", 0) + manifest.get("flagged", 0) == len(rows)
    if not ok:
        raise FlowError("s3(raw)->lambda(processor)", "tickets_quarantined")
    log("INFO", "manifest.ready", f"{run}-batch", boundary="s3(raw)->lambda(processor)", record_count=len(rows))

    valid_key = f"validated/{day_key}"
    s3.copy_object(Bucket=env["B5"], Key=valid_key, CopySource={"Bucket": env["B4"], "Key": valid_key})
    log("INFO", "validated.copied", f"{run}-batch", boundary="flow->s3(validated)", bucket=env["B5"], key=valid_key)

    run_enrich(ecs, env, run)
    log("INFO", "job.finished", f"{run}-job", boundary="flow->ecs(enrich)")

    subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"], check=True)
    log("INFO", "model.warmed", run, boundary="flow->sagemaker(refund_risk)")

    now = datetime.now(timezone.utc)
    sent, failed = [], 0
    for story, ticket, b in picks:
        ev = cancellation_event(ticket, b, now)
        cid = f"{run}-{b['pnr']}"
        code = post(env["API"], env["KEY"], cid, ev)
        sent.append({"story": story, "event_id": ev["event_id"], "pnr": b["pnr"], "ticket_number": ticket, "http": code})
        if 200 <= code < 300:
            log("INFO", "cancellation.posted", cid, boundary="flow->api(cancellations)", event_id=ev["event_id"])
        else:
            failed += 1
            log("ERROR", "cancellation.rejected", cid, boundary="flow->api(cancellations)", event_id=ev["event_id"],
                error_type="HTTPError", error_code=f"http_{code}")
    RUNS.mkdir(exist_ok=True)
    (RUNS / f"{run}.json").write_text(json.dumps({"run": run, "file": name, "events": sent}, indent=1) + "\n")
    if failed:
        raise FlowError("flow->api(cancellations)", "post_failed")
    log("INFO", "flow.finished", run, record_count=len(sent), duration_ms=round((time.monotonic() - started) * 1000, 1))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (letters, digits, hyphens, at most 40)")
    ap.add_argument("--dry-run", action="store_true", help="pick, write and validate locally; no AWS calls")
    a = ap.parse_args()
    if not RUN_OK.fullmatch(a.run):
        print("run id: letters, digits and hyphens only, at most 40 characters", file=sys.stderr)
        return 2
    try:
        flow(a.run, a.dry_run, os.environ)
    except FlowError as e:
        log("ERROR", "flow.failed", a.run, boundary=e.boundary, error_type="FlowError", error_code=e.code)
    except ClientError as e:
        log("ERROR", "flow.failed", a.run, boundary="flow->aws", error_type="ClientError", error_code=e.response["Error"]["Code"])
    except WaiterError:
        log("ERROR", "flow.failed", a.run, boundary="flow->ecs(enrich)", error_type="WaiterError", error_code="task_timeout")
    except (urllib.error.URLError, TimeoutError) as e:
        log("ERROR", "flow.failed", a.run, boundary="flow->api(cancellations)", error_type=type(e).__name__, error_code="unreachable")
    except subprocess.CalledProcessError:
        log("ERROR", "flow.failed", a.run, boundary="flow->sagemaker(refund_risk)", error_type="CalledProcessError", error_code="warm_failed")
    else:
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
