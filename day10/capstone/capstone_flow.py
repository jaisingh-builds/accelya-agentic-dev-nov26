#!/usr/bin/env python3
"""Capstone R1: run the whole flow end to end, for one run id.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/capstone_flow.py --run $L-d10-001            # all six steps
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --from 5   # resume at step 3-6 (the chosen tickets are kept)

booking -> ticket issue CSV -> Module 4 (raw/ -> validated/ + manifest) -> copy to the Module 5 bucket ->
Module 5 (Fargate enrich -> curated/ Parquet) -> warm the model -> Modules 6-8 (one cancellation per ticket through the API).

Correlation ids (the trace in Lab 1 follows them): <run>-batch (Module 4), <run>-job (Module 5), <run>-<PNR> (per ticket).
The booking is SEEDED from day8's reference data (no booking events on a queue). Configuration comes only from the
environment that day10/scripts/env.sh exports (B4, B5, CL5, TD5, SUBNET5, SG5, API, KEY, TICKETS, EP).
"""
import argparse
import csv
import io
import json
import math
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
import validator  # noqa: E402  (the reviewed Day 4 rule engine: rows are checked before they are uploaded)

REF = ROOT / "day8" / "src" / "decider" / "ref"
BOOKINGS = json.loads((REF / "bookings.json").read_text())["bookings"]
POLICY = json.loads((REF / "policy.json").read_text())
MODEL = json.loads((ROOT / "day8" / "model" / "model.json").read_text())
RULES_PATH = ROOT / "day4" / "src" / "processor" / "rules" / "validation_rules.json"
RUNS = ROOT / "day10" / "capstone" / "runs"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency", "agency_iata"]
FAMILY = {**dict.fromkeys("YBM", "FLEX"), **dict.fromkeys("KLQV", "SAVER"), **dict.fromkeys("JCD", "BUSINESS")}
PCT = {"FLEX": 100, "BUSINESS": 100, "SAVER": 75}
AGENCIES = ["14300001", "14300002", "14300003"]          # IATA agency numbers: 8 digits (rule R-09)
APPROVES, HIGH_VALUE = 5, 1                              # 6 tickets: five that settle, one that waits for a person
RUN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{3,38}$")


def need(*names):
    missing = [n for n in names if not os.environ.get(n) or os.environ[n] == "none"]
    if missing:
        sys.exit(f"not set: {', '.join(missing)}. Run: source day10/scripts/env.sh <your-id>  (the estate must be deployed)")
    return [os.environ[n] for n in names]


def log(msg):
    print(f"  {msg}", flush=True)


# ---------------------------------------------------------------------------------------------- choose the tickets
def risk_score(booking, hours):
    """The model card's formula, used ONLY to choose tickets that sit in the auto_approve band (the decider asks the endpoint)."""
    fam = FAMILY[booking["fare_class"]]
    refund = float(booking["fare_amount"]) * PCT[fam] / 100
    x = {"amount_ratio": refund / float(POLICY["high_value_threshold"][booking["currency"]]), "log_hours": math.log1p(hours),
         "family_business": int(fam == "BUSINESS"), "family_saver": int(fam == "SAVER")}
    z = MODEL["intercept"] + sum(c * x[f] for c, f in zip(MODEL["coef"], MODEL["features"]))
    return 1 / (1 + math.exp(-z))


def hours_before(booking, now):
    departs = datetime.strptime(booking["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return max((departs - now).total_seconds() / 3600, 1)


def used_tickets(table):
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def row_for(ticket, today, idx):
    b = BOOKINGS[ticket]
    return {"pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "issue_date": today, "fare_amount": b["fare_amount"], "currency": b["currency"],
            "agency_iata": AGENCIES[idx % len(AGENCIES)]}


def choose(run, now, used):
    """6 bookings of airline AI: five low-risk ones that the decider approves and one high-value fare (MANUAL_REVIEW)."""
    today = now.strftime("%Y-%m-%d")
    file_rules, rules, _ = validator.load_rules(RULES_PATH)
    ref, _ = validator.load_ref(ROOT / "day4" / "src" / "processor" / "rules" / "ref")
    rnd = random.Random(run)

    def passes_module4(ticket):
        res = validator.classify(now.date(), COLUMNS, [row_for(ticket, today, 0)], file_rules, rules, ref)[1]
        return bool(res) and res[0]["route"] == "validated"

    ok, pnrs = [], set()
    for t, b in sorted(BOOKINGS.items()):
        if b["airline_code"] == "AI" and b["currency"] == "INR" and t not in used and b["pnr"] not in pnrs \
                and b["fare_class"] in FAMILY and hours_before(b, now) >= 72 and passes_module4(t):
            ok.append(t)
    low = [t for t in ok if FAMILY[BOOKINGS[t]["fare_class"]] in ("FLEX", "SAVER") and float(BOOKINGS[t]["fare_amount"]) <= 12000
           and risk_score(BOOKINGS[t], hours_before(BOOKINGS[t], now)) < 0.30]
    high = [t for t in ok if FAMILY[BOOKINGS[t]["fare_class"]] == "BUSINESS" and float(BOOKINGS[t]["fare_amount"]) >= 55000]
    if len(low) < APPROVES or len(high) < HIGH_VALUE:
        sys.exit("not enough unused AI bookings left for a run: use a fresh estate or ask the trainer")
    rnd.shuffle(low)
    rnd.shuffle(high)
    picked, seen = [], set()
    for story, pool, n in (("approve", low, APPROVES), ("highvalue", high, HIGH_VALUE)):
        got = 0
        for t in pool:
            if BOOKINGS[t]["pnr"] in seen:
                continue
            seen.add(BOOKINGS[t]["pnr"])
            fam = FAMILY[BOOKINGS[t]["fare_class"]]
            expect = "R-HIGHVALUE" if story == "highvalue" else f"R-{fam}"
            picked.append({"story": story, "ticket_number": t, "pnr": BOOKINGS[t]["pnr"], "fare_class": BOOKINGS[t]["fare_class"],
                           "fare_amount": BOOKINGS[t]["fare_amount"],
                           "expect_decision": "MANUAL_REVIEW" if story == "highvalue" else "APPROVE", "expect_rule": expect})
            got += 1
            if got == n:
                break
    return picked


# ------------------------------------------------------------------------------------------------------- the steps
def step1_ticket_issue(run, now, tickets):
    today = now.strftime("%Y-%m-%d")
    name = f"ticket_issue_AI_{today}_{run}.csv"
    rows = [row_for(t["ticket_number"], today, i) for i, t in enumerate(tickets)]
    file_rules, rules, sha = validator.load_rules(RULES_PATH)
    ref, _ = validator.load_ref(ROOT / "day4" / "src" / "processor" / "rules" / "ref")
    file_res, results = validator.classify(now.date(), COLUMNS, rows, file_rules, rules, ref)
    bad = [(r["line"], r["rule"], r["reason"]) for r in results if r["route"] != "validated"] if file_res["route"] == "accepted" \
        else [file_res]
    if bad:
        sys.exit(f"the ticket issue file fails the Module 4 rules {sha}: {bad}")
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    log(f"1. ticket issue: {name}  {len(rows)} rows, all pass validation_rules.json (rules {sha})")
    return name, today, buf.getvalue().encode()


def step2_module4(run, b4, name, today, body):
    s3 = boto3.client("s3")
    s3.put_object(Bucket=b4, Key=f"raw/{name}", Body=body, ContentType="text/csv", Metadata={"correlation-id": f"{run}-batch"})
    manifest_key = f"manifests/business_date={today}/{name}.manifest.json"
    deadline = time.time() + 240
    while time.time() < deadline:
        try:
            m = json.loads(s3.get_object(Bucket=b4, Key=manifest_key)["Body"].read())
            break
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
            time.sleep(4)
    else:
        sys.exit(f"no manifest {manifest_key} after 240 s: read the processor log group and the DLQ ($DLQ4)")
    if m.get("file_route") != "accepted" or not m.get("balanced") or m.get("validated", 0) + m.get("flagged", 0) != 6:
        sys.exit(f"Module 4 did not accept all 6 rows: {json.dumps(m)[:400]}")
    log(f"2. Module 4: manifest balanced, validated={m['validated']} flagged={m.get('flagged', 0)} (cid {m.get('correlation_id')})")
    return f"validated/business_date={today}/{name}"


def step3_wire(b4, b5, key):
    boto3.client("s3").copy_object(Bucket=b5, Key=key, CopySource={"Bucket": b4, "Key": key})
    log(f"3. wired 4 -> 5: s3://{b4}/{key} copied to s3://{b5}/{key}")


def step4_module5(run, cluster, task_def, subnet, sg):
    ecs = boto3.client("ecs")
    out = ecs.run_task(cluster=cluster, taskDefinition=task_def, launchType="FARGATE",
                       networkConfiguration={"awsvpcConfiguration": {"subnets": [subnet], "securityGroups": [sg], "assignPublicIp": "ENABLED"}},
                       overrides={"containerOverrides": [{"name": "enrich", "environment": [{"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if out.get("failures") or not out.get("tasks"):
        sys.exit(f"run-task failed: {out.get('failures')}")
    arn = out["tasks"][0]["taskArn"]
    ecs.get_waiter("tasks_stopped").wait(cluster=cluster, tasks=[arn], WaiterConfig={"Delay": 6, "MaxAttempts": 60})
    t = ecs.describe_tasks(cluster=cluster, tasks=[arn])["tasks"][0]
    code = t["containers"][0].get("exitCode")
    if code != 0:
        sys.exit(f"the enrich task exited with {code}: {t.get('stoppedReason')} (exit codes: day5/job/enrich.py header)")
    log(f"4. Module 5: Fargate task {arn.rsplit('/', 1)[-1][:12]} STOPPED, exit 0 (cid {run}-job)")


def step5_warm():
    if not os.environ.get("EP") or os.environ["EP"] == "none":
        sys.exit("EP is not set: the model endpoint is not deployed (R-NOMODEL would follow)")
    r = subprocess.run([sys.executable, str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"], capture_output=True, text=True)
    if r.returncode != 0 or "warm:" not in r.stdout:
        sys.exit(f"warm-up failed: {r.stdout[-300:]} {r.stderr[-300:]}")
    log("5. model warm: " + r.stdout.strip().splitlines()[-1])


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def cancellation(ticket, now):
    b = BOOKINGS[ticket]
    return {"event_id": f"evt-{b['pnr']}-01", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}


def step6_cancellations(run, api, key, tickets):
    sent = []
    for t in tickets:
        ev = cancellation(t["ticket_number"], datetime.now(timezone.utc))
        code = post(api, key, f"{run}-{t['pnr']}", ev)
        sent.append({**t, "event_id": ev["event_id"], "http": code})
        log(f"6. POST {ev['event_id']:<16} {t['story']:<9} -> HTTP {code}  (cid {run}-{t['pnr']})")
    if any(s["http"] != 200 for s in sent):
        sys.exit("an event was refused by the API: see the HTTP codes above (400 = schema, 403 = key)")
    return sent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (the correlation prefix)")
    ap.add_argument("--from", dest="start", type=int, default=1, choices=[1, 3, 4, 5, 6],
                    help="resume at this step (1 = start over; 2 is not offered: the CSV is rebuilt only in step 1)")
    a = ap.parse_args()
    if not RUN_RE.match(a.run):
        sys.exit("run id: lower-case letters, digits and hyphens, 4-39 characters")
    b4, b5, cl5, td5, subnet5, sg5, api, key, tickets_table = need("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "TICKETS")
    RUNS.mkdir(parents=True, exist_ok=True)
    record = RUNS / f"{a.run}.json"
    now = datetime.now(timezone.utc)
    if a.start > 1 and record.exists():
        saved = json.loads(record.read_text())
        tickets, today, name = saved["tickets"], saved["business_date"], saved["file"]
        body = None
    else:
        tickets = choose(a.run, now, used_tickets(tickets_table))
        name, today, body = step1_ticket_issue(a.run, now, tickets)
        record.write_text(json.dumps({"run": a.run, "business_date": today, "file": name, "tickets": tickets}, indent=1) + "\n")
    print(f"run {a.run}: {len(tickets)} tickets {[t['pnr'] for t in tickets]}")
    key_validated = f"validated/business_date={today}/{name}"
    if a.start <= 2:
        key_validated = step2_module4(a.run, b4, name, today, body)
    if a.start <= 3:
        step3_wire(b4, b5, key_validated)
    if a.start <= 4:
        step4_module5(a.run, cl5, td5, subnet5, sg5)
    if a.start <= 5:
        step5_warm()
    sent = step6_cancellations(a.run, api, key, tickets)
    saved = json.loads(record.read_text())
    saved.update(sent=sent, sent_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    record.write_text(json.dumps(saved, indent=1) + "\n")
    print(f"done: {len(sent)} cancellations accepted by the API -> {record.relative_to(ROOT)}")
    print(f"next: python3 day9/scripts/insights.py trace 30 --run {a.run}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
