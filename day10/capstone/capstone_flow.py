#!/usr/bin/env python3
"""Day 10 capstone, Lab 1 (R1): one run end to end - booking -> ticket issue -> curated -> cancellation -> decision.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/capstone_flow.py --run $L-d10-001              # the whole flow on AWS
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run    # build + validate the file and events locally

Steps (each prints one line; any failure stops the run with exit 1):
  1 issue    pick 6 AI bookings from day8/src/decider/ref/bookings.json (the decider knows them), write
             ticket_issue_AI_<today>_<run>.csv with the Module 4 columns, checked against the Module 4 rules first
  2 batch    upload to s3://$B4/raw/<file> with metadata correlation-id=<run>-batch; wait for the manifest
  3 wire     copy the file's validated/ output from $B4 to the same key in $B5
  4 enrich   ecs run-task (Fargate) on $CL5 / $TD5, container 'enrich', CORRELATION_ID=<run>-job; wait for exit 0
  5 warm     python3 day8/scripts/invoke_model.py --warm (a cold endpoint gives R-NOMODEL)
  6 cancel   POST one cancellation per ticket to $API (x-api-key, X-Correlation-Id=<run>-<PNR>), event_id <run>-<PNR>
  7 decided  wait until every event_id has a stored decision in $IDEM, and print it

Writes day10/runs/<run>.json: the tickets, event ids, HTTP codes and stored decisions (Lab 2 and Lab 3 read it).
No passenger_name / contact_email is sent: both are optional in cancellation-event v1, and nothing here needs them.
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
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
FAMILIES = json.loads((ROOT / "day8/src/decider/ref/refund_rules.json").read_text())["fare_families"]
FAMILY = {c: fam for fam, classes in FAMILIES.items() for c in classes}
RUNS = ROOT / "day10" / "runs"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
           "agency_iata"]
AGENCY_IATA = "14399001"            # synthetic 8-digit IATA agency number (R-09); not a real agency
AIRLINE = "AI"

sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))


def say(step, msg):
    print(f"  [{step:<7}] {msg}", flush=True)


def fail(step, msg):
    say(step, "FAILED: " + msg)
    sys.exit(1)


# ---------- step 1: ticket issue (pure, no AWS) ----------

def rules_path():
    """The Module 4 rules the deployed processor uses (deploy_estate.sh copies them), else the reviewed copy."""
    p = ROOT / "day4/src/processor/rules/validation_rules.json"
    return p if p.exists() else ROOT / "day9/given/day4/validation_rules.json"


def ticket_row(ticket, today):
    b = BOOKINGS[ticket]
    return {"pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "issue_date": today.isoformat(), "fare_amount": b["fare_amount"],
            "currency": b["currency"], "agency_iata": AGENCY_IATA}


def validate(rows, today):
    """Run the Module 4 classifier on the rows. Returns the list of (row, result) that did NOT validate."""
    from validator import classify, load_ref, load_rules
    file_rules, rules, _ = load_rules(rules_path())
    ref, _ = load_ref(ROOT / "day4/src/processor/rules/ref")
    file_res, results = classify(today, COLUMNS, rows, file_rules, rules, ref)
    if file_res["route"] != "accepted":
        return [(None, file_res)]
    return [(row, r) for row, r in zip(rows, results) if r["route"] != "validated"]


def pick_tickets(run, today, used):
    """6 AI tickets, distinct PNRs, departing at least 2 days from now, not yet in the ticket-state table.
    The mix gives every path something to show: APPROVE (scored by the model), R-HIGHVALUE, R-NOSHOW."""
    rnd = random.Random(run)
    threshold = Decimal(POLICY["high_value_threshold"]["INR"])
    taken, pnrs = set(used), set()

    def ok(t, b):
        return (b["airline_code"] == AIRLINE and b["currency"] == "INR" and t not in taken and b["pnr"] not in pnrs
                and b["fare_class"] in FAMILY
                and datetime.strptime(b["journey_date"], "%Y-%m-%d").date() >= today + timedelta(days=2)
                and not validate([ticket_row(t, today)], today))

    def pick(story, pred):
        cands = sorted(t for t, b in BOOKINGS.items() if ok(t, b) and pred(b))
        if not cands:
            fail("issue", f"no unused AI booking left for story '{story}'")
        t = rnd.choice(cands)
        taken.add(t)
        pnrs.add(BOOKINGS[t]["pnr"])
        return t

    fam = lambda b: FAMILY[b["fare_class"]]                                          # noqa: E731
    fare = lambda b: Decimal(b["fare_amount"])                                       # noqa: E731
    return [
        ("flex", pick("flex", lambda b: fam(b) == "FLEX" and fare(b) <= 15000)),
        ("flex2", pick("flex2", lambda b: fam(b) == "FLEX" and fare(b) <= 30000)),
        ("saver", pick("saver", lambda b: fam(b) == "SAVER")),
        ("business", pick("business", lambda b: fam(b) == "BUSINESS" and fare(b) < threshold)),
        ("highvalue", pick("highvalue", lambda b: fam(b) in ("FLEX", "BUSINESS") and fare(b) >= threshold)),
        ("noshow", pick("noshow", lambda b: fam(b) == "SAVER")),
    ]


def csv_bytes(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode("utf-8")


def cancellation(run, ticket, now, story):
    b = BOOKINGS[ticket]
    return {"event_id": f"{run}-{b['pnr']}", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "journey_date": b["journey_date"], "departure_status": "scheduled",
            "no_show_flag": story == "noshow", "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def expected(story, ticket):
    """What the rules alone say (step 5e before the model): the model may turn an APPROVE into MANUAL_REVIEW."""
    b = BOOKINGS[ticket]
    if story == "noshow":
        return "REJECT R-NOSHOW"
    pct = 75 if FAMILY[b["fare_class"]] == "SAVER" else 100
    refund = (Decimal(b["fare_amount"]) * pct / 100).quantize(Decimal("0.01"))
    if refund >= Decimal(POLICY["high_value_threshold"]["INR"]):
        return "MANUAL_REVIEW R-HIGHVALUE"
    return f"APPROVE R-{FAMILY[b['fare_class']]} (or MANUAL_REVIEW R-RISK/R-RISKHIGH/R-NOMODEL)"


# ---------- AWS steps ----------

def used_tickets(table):
    if not table:
        return set()
    import boto3
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def wait_for(step, what, check, timeout, every=5):
    t0 = time.time()
    while time.time() - t0 < timeout:
        got = check()
        if got:
            return got
        time.sleep(every)
    fail(step, f"timed out after {timeout}s waiting for {what}")


def s3_json(s3, bucket, key):
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except s3.exceptions.NoSuchKey:
        return None


def s3_exists(s3, bucket, key):
    try:
        s3.head_object(Bucket=bucket, Key=key)
        return True
    except Exception:                                                 # 404 / 403 on a missing key
        return False


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key,
                                          "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (also the correlation prefix)")
    ap.add_argument("--dry-run", action="store_true", help="steps 1 and 6 locally only: no AWS call")
    a = ap.parse_args()
    run = a.run
    if not all(c.isalnum() or c == "-" for c in run) or len(run) > 33:
        print("run id: letters, digits and hyphens, at most 33 characters (event_id = <run>-<PNR>, 40 max)")
        return 2
    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    name = f"ticket_issue_{AIRLINE}_{today.isoformat()}_{run}.csv"
    env = {k: os.environ.get(k) for k in ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "IDEM", "TICKETS")}
    if not a.dry_run:
        missing = [k for k, v in env.items() if not v]
        if missing:
            print("not set: " + " ".join(missing) + "  ->  source day10/scripts/env.sh <your-id> (estate deployed?)")
            return 2

    # 1. booking -> ticket issue
    stories = pick_tickets(run, today, set() if a.dry_run else used_tickets(env["TICKETS"]))
    rows = [ticket_row(t, today) for _, t in stories]
    bad = validate(rows, today)
    if bad:
        fail("issue", f"rows fail the Module 4 rules: {[r for _, r in bad]}")
    body = csv_bytes(rows)
    RUNS.mkdir(exist_ok=True)
    (RUNS / name).write_bytes(body)
    say("issue", f"{name}: {len(rows)} rows, all validate against {rules_path().relative_to(ROOT).as_posix()}")
    events = [(story, t, cancellation(run, t, now, story)) for story, t in stories]
    state = {"run": run, "file": name, "business_date": today.isoformat(),
             "tickets": [{"story": s, "ticket_number": t, "pnr": e["pnr"], "event_id": e["event_id"],
                          "fare_amount": e["fare_amount"], "expect": expected(s, t)} for s, t, e in events]}
    for x in state["tickets"]:
        say("issue", f"{x['pnr']} {x['ticket_number']} {x['story']:<9} expect {x['expect']}")
    if a.dry_run:
        (RUNS / f"{run}.json").write_text(json.dumps({**state, "dry_run": True,
                                                      "events": [e for _, _, e in events]}, indent=1) + "\n")
        say("dry-run", f"no AWS call made; file and events in day10/runs/ ({name}, {run}.json)")
        return 0

    import boto3
    s3 = boto3.client("s3")

    # 2. Module 4: raw -> validated + manifest
    s3.put_object(Bucket=env["B4"], Key=f"raw/{name}", Body=body, ContentType="text/csv",
                  Metadata={"correlation-id": f"{run}-batch"})
    say("batch", f"uploaded s3://{env['B4']}/raw/{name}  correlation-id={run}-batch")
    mkey = f"manifests/business_date={today.isoformat()}/{name}.manifest.json"
    m = wait_for("batch", mkey, lambda: s3_json(s3, env["B4"], mkey), 300)
    if m.get("file_route") != "accepted" or m.get("validated", 0) + m.get("flagged", 0) != len(rows) or not m.get("balanced"):
        fail("batch", f"manifest says route={m.get('file_route')} validated={m.get('validated')} "
                      f"flagged={m.get('flagged')} balanced={m.get('balanced')}")
    say("batch", f"manifest: accepted, validated={m['validated']} flagged={m.get('flagged', 0)} balanced")

    # 3. wire 4 -> 5
    vkey = f"validated/business_date={today.isoformat()}/{name}"
    wait_for("wire", vkey, lambda: s3_exists(s3, env["B4"], vkey), 60)
    s3.copy_object(Bucket=env["B5"], Key=vkey, CopySource={"Bucket": env["B4"], "Key": vkey},
                   MetadataDirective="COPY")
    say("wire", f"copied {vkey}  {env['B4']} -> {env['B5']}")

    # 4. Module 5: ECS Fargate enrich task
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=env["CL5"], taskDefinition=env["TD5"], launchType="FARGATE", count=1,
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [env["SUBNET5"]],
                                                                   "securityGroups": [env["SG5"]],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures") or not r.get("tasks"):
        fail("enrich", f"run-task failures: {r.get('failures')}")
    arn = r["tasks"][0]["taskArn"]
    say("enrich", f"task {arn.rsplit('/', 1)[-1]} started, CORRELATION_ID={run}-job; waiting for STOPPED")
    ecs.get_waiter("tasks_stopped").wait(cluster=env["CL5"], tasks=[arn], WaiterConfig={"Delay": 10, "MaxAttempts": 60})
    task = ecs.describe_tasks(cluster=env["CL5"], tasks=[arn])["tasks"][0]
    code = next((c.get("exitCode") for c in task["containers"] if c["name"] == "enrich"), None)
    if code != 0:
        fail("enrich", f"exit code {code} ({task.get('stoppedReason')})")
    say("enrich", "STOPPED, exit 0: curated Parquet rebuilt")

    # 5. warm the model
    w = subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"], cwd=ROOT)
    say("warm", "endpoint warmed" if w.returncode == 0 else f"warm exited {w.returncode}: expect R-NOMODEL")

    # 6. Modules 6-8: one cancellation per ticket through the API
    codes = []
    for (story, t, e), x in zip(events, state["tickets"]):
        x["http"] = post(env["API"], env["KEY"], f"{run}-{e['pnr']}", e)
        codes.append(x["http"])
        say("cancel", f"POST {e['event_id']:<22} X-Correlation-Id={run}-{e['pnr']}  HTTP {x['http']}")
    if any(c not in (200, 202) for c in codes):
        (RUNS / f"{run}.json").write_text(json.dumps(state, indent=1) + "\n")
        fail("cancel", f"API answered {codes}")

    # 7. every event decided (stored in the idempotency table)
    ddb = boto3.client("dynamodb")

    def decided():
        out = {}
        for x in state["tickets"]:
            it = ddb.get_item(TableName=env["IDEM"], Key={"event_id": {"S": x["event_id"]}},
                              ConsistentRead=True).get("Item")
            if not it:
                return None
            out[x["event_id"]] = json.loads(it["record"]["S"])
        return out

    got = wait_for("decided", "a stored decision for every event", decided, 240, every=10)
    for x in state["tickets"]:
        rec = got[x["event_id"]]
        x.update(decision=rec["decision"], refund_rule_id=rec["refund_rule_id"], refund_amount=rec["refund_amount"])
        say("decided", f"{x['event_id']:<22} {rec['decision']:<13} {rec['refund_rule_id']}")
    (RUNS / f"{run}.json").write_text(json.dumps(state, indent=1) + "\n")
    print(f"run {run}: 6 tickets issued, curated, cancelled and decided  ->  day10/runs/{run}.json")
    print(f"next: python3 day9/scripts/insights.py trace 30 --run {run}")
    print(f"      python3 day9/scripts/insights.py trace 30 --run {run}-{state['tickets'][4]['pnr']}   (the high-value one)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
