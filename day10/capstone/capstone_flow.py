#!/usr/bin/env python3
"""Capstone Lab 1 (R1): one run end to end through the estate that Modules 4 to 8 built.

    booking -> ticket issue CSV -> Module 4 (raw/ -> validated/ + manifest)
            -> wire 4->5 (copy validated/ to the container bucket)
            -> Module 5 (ECS Fargate enrich -> curated/ Parquet)
            -> warm the model -> Modules 6-8 (one cancellation per ticket through the API -> decider)

Usage (from the repo root, after `source day10/scripts/env.sh <id>`):
    python day10/capstone/capstone_flow.py --run $L-d10-001
    python day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run     # build + validate locally, touch nothing

Correlation ids, so the run can be traced in CloudWatch alone:
    <run>-batch   Module 4 (S3 object metadata correlation-id)
    <run>-job     Module 5 (container env CORRELATION_ID)
    <run>-<PNR>   Modules 6-8 (X-Correlation-Id header), one per ticket

Writes day10/runs/<run>.json (git-ignored): the tickets, event ids and expected outcomes, for Labs 2 and 3.
Logs identifiers and counts only: no fares, no passenger data.
"""
import argparse
import csv
import io
import json
import os
import random
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day4/src/processor"))
from validator import classify, load_ref, load_rules  # noqa: E402  (Module 4's own rules, run locally first)

RULES = ROOT / "day4/src/processor/rules/validation_rules.json"
REF_DIR = ROOT / "day4/src/processor/rules/ref"
BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
RUNS = ROOT / "day10" / "runs"
HEADER = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
          "agency_iata"]
AGENCY_IATA = "14300011"                      # synthetic 8-digit agency number
FAMILY = {**dict.fromkeys("YBM", "FLEX"), **dict.fromkeys("KLQV", "SAVER"), **dict.fromkeys("JCD", "BUSINESS")}
N_TICKETS = 6


def say(msg):
    print(f"{datetime.now(timezone.utc):%H:%M:%S}Z  {msg}", flush=True)


# ---------------------------------------------------------------- 1. booking -> ticket issue
def used_tickets(ddb, table):
    """Tickets the decider has already seen (ticket-state table): never reuse them, or the run collides with an old one."""
    if not (ddb and table):
        return set()
    out, kw = set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def pick_bookings(run, today, used):
    """6 AI bookings, distinct PNRs, departing at least 2 days out, never used before.
    One BUSINESS fare at or above the high-value threshold gives a MANUAL_REVIEW (R-HIGHVALUE) to follow."""
    threshold = float(POLICY["high_value_threshold"]["INR"])
    soon = today + timedelta(days=2)

    def ok(t, b):
        return (b["airline_code"] == "AI" and b["currency"] == "INR" and t not in used
                and b["fare_class"] in FAMILY and date.fromisoformat(b["journey_date"]) >= soon)

    cands = sorted(t for t, b in BOOKINGS.items() if ok(t, b))
    rnd, picked, pnrs = random.Random(run), [], set()

    def take(pred):
        pool = [t for t in cands if t not in picked and BOOKINGS[t]["pnr"] not in pnrs and pred(BOOKINGS[t])]
        if not pool:
            return False
        t = rnd.choice(pool)
        picked.append(t)
        pnrs.add(BOOKINGS[t]["pnr"])
        return True

    if not take(lambda b: FAMILY[b["fare_class"]] == "BUSINESS" and float(b["fare_amount"]) >= threshold):
        sys.exit("no unused high-value AI booking left: use a fresh estate or ask the trainer")
    take(lambda b: FAMILY[b["fare_class"]] == "FLEX")
    take(lambda b: FAMILY[b["fare_class"]] == "SAVER")
    while len(picked) < N_TICKETS:
        if not take(lambda b: float(b["fare_amount"]) < threshold):
            sys.exit(f"only {len(picked)} unused AI bookings left: use a fresh estate or ask the trainer")
    return picked


def ticket_issue_csv(tickets, today):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(HEADER)
    for t in tickets:
        b = BOOKINGS[t]
        w.writerow([b["pnr"], t, b["airline_code"], b["fare_class"], b["od_pair"], today.isoformat(),
                    b["fare_amount"], b["currency"], AGENCY_IATA])
    return buf.getvalue()


def validate_locally(text, today):
    """Run Module 4's validator on the file before it leaves this machine: every row must route to validated."""
    file_rules, rules, _ = load_rules(RULES)
    ref, _ = load_ref(REF_DIR)
    rows = list(csv.DictReader(io.StringIO(text)))
    file_res, results = classify(today, HEADER, rows, file_rules, rules, ref)
    bad = [r for r in results if r["route"] != "validated"]
    if file_res["route"] != "accepted" or bad:
        sys.exit(f"local validation failed: file={file_res} rows={bad}")
    say(f"validated locally: {len(results)} rows, all route to validated/")


# ---------------------------------------------------------------- 2. Module 4
def upload_and_wait_manifest(s3, b4, name, text, today, cid, timeout=300):
    s3.put_object(Bucket=b4, Key=f"raw/{name}", Body=text.encode(), ContentType="text/csv",
                  Metadata={"correlation-id": cid})
    say(f"m4: uploaded s3://{b4}/raw/{name}  correlation-id={cid}")
    key = f"manifests/business_date={today.isoformat()}/{name}.manifest.json"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            m = json.loads(s3.get_object(Bucket=b4, Key=key)["Body"].read())
            break
        except s3.exceptions.NoSuchKey:
            time.sleep(5)
    else:
        sys.exit(f"m4: no manifest after {timeout}s: python day9/scripts/insights.py trace 30 --run {cid}")
    say(f"m4: manifest route={m.get('file_route')} validated={m.get('validated')} flagged={m.get('flagged')} "
        f"quarantined={m.get('quarantined')} balanced={m.get('balanced')}")
    if m.get("file_route") != "accepted" or m.get("validated", 0) + m.get("flagged", 0) != N_TICKETS:
        sys.exit("m4: not every ticket reached validated/: stop here and look at the manifest")
    return f"validated/business_date={today.isoformat()}/{name}"


# ---------------------------------------------------------------- 3. wire 4 -> 5
def copy_validated(s3, b4, b5, key):
    s3.copy_object(Bucket=b5, Key=key, CopySource={"Bucket": b4, "Key": key}, MetadataDirective="COPY")
    say(f"4->5: copied {key} to s3://{b5}/")


# ---------------------------------------------------------------- 4. Module 5
def run_enrich(ecs, cluster, taskdef, subnet, sg, cid):
    r = ecs.run_task(
        cluster=cluster, taskDefinition=taskdef, launchType="FARGATE", count=1,
        networkConfiguration={"awsvpcConfiguration": {"subnets": [subnet], "securityGroups": [sg],
                                                      "assignPublicIp": "ENABLED"}},
        overrides={"containerOverrides": [{"name": "enrich",
                                           "environment": [{"name": "CORRELATION_ID", "value": cid}]}]})
    if r.get("failures") or not r.get("tasks"):
        sys.exit(f"m5: run-task failed: {r.get('failures')}")
    arn = r["tasks"][0]["taskArn"]
    say(f"m5: task started {arn.rsplit('/', 1)[-1]}  CORRELATION_ID={cid}  (waiting for STOPPED)")
    ecs.get_waiter("tasks_stopped").wait(cluster=cluster, tasks=[arn], WaiterConfig={"Delay": 10, "MaxAttempts": 90})
    t = ecs.describe_tasks(cluster=cluster, tasks=[arn])["tasks"][0]
    c = next(c for c in t["containers"] if c["name"] == "enrich")
    say(f"m5: STOPPED exit={c.get('exitCode')} reason={t.get('stoppedReason')}")
    if c.get("exitCode") != 0:
        sys.exit(f"m5: enrich exit {c.get('exitCode')}: python day9/scripts/insights.py trace 30 --run {cid}")


# ---------------------------------------------------------------- 5. warm the model
def warm_model():
    say("model: warming the endpoint (a cold endpoint gives R-NOMODEL)")
    rc = subprocess.call([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"], cwd=ROOT)
    if rc != 0:
        say(f"model: warm-up returned {rc}: decisions the model would score may come back R-NOMODEL")


# ---------------------------------------------------------------- 6. Modules 6-8
def cancellation(run, ticket, now):
    b = BOOKINGS[ticket]
    eid = f"evt-{run}-{b['pnr']}"[:40]
    return {"event_id": eid, "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "journey_date": b["journey_date"], "departure_status": "scheduled",
            "no_show_flag": False, "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key,
                                          "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def expected(ticket):
    b = BOOKINGS[ticket]
    pct = 75 if FAMILY[b["fare_class"]] == "SAVER" else 100
    refund = float(b["fare_amount"]) * pct / 100
    if refund >= float(POLICY["high_value_threshold"][b["currency"]]):
        return "MANUAL_REVIEW R-HIGHVALUE"
    return f"APPROVE R-{FAMILY[b['fare_class']]} (or MANUAL_REVIEW R-RISK*/R-NOMODEL, the model decides)"


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (also the correlation prefix)")
    ap.add_argument("--dry-run", action="store_true", help="pick, build and validate the file; no AWS calls")
    ap.add_argument("--skip-warm", action="store_true", help="don't warm the model endpoint")
    a = ap.parse_args()
    run = a.run
    today = datetime.now(timezone.utc).date()
    name = f"ticket_issue_AI_{today.isoformat()}_{run}.csv"

    env = {k: os.environ.get(k, "") for k in ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "TICKETS")}
    missing = [k for k, v in env.items() if not v or v == "None"]
    if missing and not a.dry_run:
        print(f"not set: {', '.join(missing)}  ->  source day10/scripts/env.sh <your-id>")
        return 2

    ddb = None
    if not a.dry_run:
        import boto3
        s3, ecs, ddb = boto3.client("s3"), boto3.client("ecs"), boto3.client("dynamodb")

    tickets = pick_bookings(run, today, used_tickets(ddb, env["TICKETS"]))
    text = ticket_issue_csv(tickets, today)
    RUNS.mkdir(exist_ok=True)
    (RUNS / name).write_text(text)
    say(f"booking -> ticket issue: {len(tickets)} AI tickets -> day10/runs/{name}")
    validate_locally(text, today)

    now = datetime.now(timezone.utc)
    events = [cancellation(run, t, now) for t in tickets]
    record = {"run": run, "business_date": today.isoformat(), "file": name,
              "correlation": {"batch": f"{run}-batch", "job": f"{run}-job", "event": f"{run}-<PNR>"},
              "tickets": [{"pnr": e["pnr"], "ticket_number": e["ticket_number"], "event_id": e["event_id"],
                           "correlation_id": f"{run}-{e['pnr']}", "expect": expected(e["ticket_number"])}
                          for e in events]}
    out = RUNS / f"{run}.json"

    if a.dry_run:
        out.write_text(json.dumps(record, indent=1) + "\n")
        for t in record["tickets"]:
            say(f"  {t['pnr']}  {t['ticket_number']}  {t['event_id']}  expect {t['expect']}")
        say(f"dry run: nothing sent  ->  day10/runs/{run}.json")
        return 0

    vkey = upload_and_wait_manifest(s3, env["B4"], name, text, today, f"{run}-batch")
    copy_validated(s3, env["B4"], env["B5"], vkey)
    run_enrich(ecs, env["CL5"], env["TD5"], env["SUBNET5"], env["SG5"], f"{run}-job")
    if not a.skip_warm:
        warm_model()

    codes = {}
    for e, t in zip(events, record["tickets"]):
        code = post(env["API"], env["KEY"], t["correlation_id"], e)
        t["http"] = code
        codes[code] = codes.get(code, 0) + 1
        say(f"m6-8: POST {e['event_id']}  X-Correlation-Id={t['correlation_id']}  HTTP {code}  expect {t['expect']}")
    out.write_text(json.dumps(record, indent=1) + "\n")
    say(f"run {run}: {len(events)} cancellations (" + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items()))
        + f")  ->  day10/runs/{run}.json")
    say(f"next: python day9/scripts/insights.py trace 30 --run {run}")
    return 0 if set(codes) <= {200, 202} else 1


if __name__ == "__main__":
    sys.exit(main())
