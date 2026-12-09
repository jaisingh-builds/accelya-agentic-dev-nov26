#!/usr/bin/env python3
"""Day 10 Lab 1 (R1): run the whole estate end to end for six tickets.

    python3 day10/capstone/capstone_flow.py --run <id>-d10-001             # needs: source day10/scripts/env.sh <id>
    python3 day10/capstone/capstone_flow.py --run <id>-d10-001 --dry-run   # step 1 + the events, no AWS at all

  1 booking -> ticket issue   6 AI bookings from day8/src/decider/ref/bookings.json (the decider knows them), one per
                              PNR, one high-value fare; ticket_issue_AI_<today>_<run>.csv in the Module 4 columns,
                              checked against day4's validation rules BEFORE anything is uploaded
  2 Module 4                  s3://$B4/raw/<file> with correlation-id=<run>-batch; wait for the manifest
  3 wire 4 -> 5               copy validated/business_date=<today>/<file> from $B4 to the same key in $B5
  4 Module 5                  ecs run-task (Fargate, enrich, CORRELATION_ID=<run>-job); wait for STOPPED, exit 0
  5 warm the model            day8/scripts/invoke_model.py --warm (a cold endpoint gives R-NOMODEL)
  6 Modules 6-8               POST one cancellation per ticket to $API, X-Correlation-Id = <run>-<PNR>

Every step either succeeds or stops the run with a reason (exit 1); nothing is retried silently. Output is
identifiers and counts only: no fare amounts, no passenger names. The run record (tickets, event_ids, what the rules
and the model card expect) is written to day10/runs/<run>.json for the trace and the reconciliation (Labs 1-2).
Correlation ids: <run>-batch (m4), <run>-job (m5), <run>-<PNR> (m6-m8), so one prefix finds the whole run.
"""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
RULES = json.loads((ROOT / "day8/src/decider/ref/refund_rules.json").read_text())
MODEL = json.loads((ROOT / "day8/model/model.json").read_text())
SCHEMA = ROOT / "day8/src/decider/schemas/cancellation-event.v1.json"   # Day 6's contract, as the deployed API uses it
DAY4 = ROOT / "day4/src/processor"
DAY4_RULES = DAY4 / "rules/validation_rules.json"                       # copied in by day9/scripts/deploy_estate.sh
DAY4_RULES_GIVEN = ROOT / "day9/given/day4/validation_rules.json"       # the same reviewed file, before the copy
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
           "agency_iata"]
AGENCY_IATA = "14303456"                                                # one synthetic issuing agency for the run
FAMILY = {c: fam for fam, classes in RULES["fare_families"].items() for c in classes}
PCT = {r["id"]: r["refund_pct"] for r in RULES["rules"]}
CENT = Decimal("0.01")
MIN_LEAD_DAYS = 5                     # journeys at least this far out: the model scores them as low risk
MANIFEST_WAIT_S, TASK_WAIT_S = 180, 600


class FlowError(Exception):
    """A step failed: the message says which one and why. Stops the run."""


# ---------------------------------------------------------------- step 1: booking -> ticket issue
def used_tickets(table):
    """Tickets already in the decider's ticket-state table: a second cancellation would be R-DUPREFUND."""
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


def refund_amount(b):
    """The refund the decider computes for a fare-family APPROVE: Decimal, ROUND_HALF_UP to the cent (decide.py)."""
    pct = Decimal(str(PCT[f"R-{FAMILY[b['fare_class']]}"]))
    return (Decimal(b["fare_amount"]) * pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def high_value_threshold(currency):
    return Decimal(POLICY["high_value_threshold"][currency])


def pick_bookings(run, today, used):
    """6 AI/INR tickets, 6 different PNRs, deterministic for a run id: 2 FLEX, 2 SAVER, 1 BUSINESS below the
    high-value threshold, 1 BUSINESS at or above it (R-HIGHVALUE: the MANUAL_REVIEW to follow)."""
    threshold = high_value_threshold("INR")
    soonest = today + timedelta(days=MIN_LEAD_DAYS)

    def ok(t, b):
        return (t not in used and b["airline_code"] == "AI" and b["currency"] == "INR" and b["fare_class"] in FAMILY
                and date.fromisoformat(b["journey_date"]) >= soonest)

    wanted = [("flex", lambda b: FAMILY[b["fare_class"]] == "FLEX"),
              ("flex", lambda b: FAMILY[b["fare_class"]] == "FLEX"),
              ("saver", lambda b: FAMILY[b["fare_class"]] == "SAVER"),
              ("saver", lambda b: FAMILY[b["fare_class"]] == "SAVER"),
              ("business", lambda b: FAMILY[b["fare_class"]] == "BUSINESS"
               and refund_amount(b) < threshold * Decimal("0.8")),
              ("highvalue", lambda b: FAMILY[b["fare_class"]] == "BUSINESS" and refund_amount(b) >= threshold)]
    seed = hashlib.sha256(run.encode()).hexdigest()
    picked, pnrs = [], set()
    for story, pred in wanted:
        cands = sorted(t for t, b in BOOKINGS.items() if ok(t, b) and b["pnr"] not in pnrs and pred(b)
                       and t not in {p[1] for p in picked})
        if not cands:
            raise FlowError(f"step 1: no unused AI booking left for a '{story}' ticket (deploy a fresh m8 stack)")
        t = min(cands, key=lambda tk: hashlib.sha256((seed + tk).encode()).hexdigest())
        picked.append((story, t))
        pnrs.add(BOOKINGS[t]["pnr"])
    return picked


def ticket_issue_csv(picked, today):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow(COLUMNS)
    for _, t in picked:
        b = BOOKINGS[t]
        w.writerow([b["pnr"], t, b["airline_code"], b["fare_class"], b["od_pair"], today.isoformat(), b["fare_amount"],
                    b["currency"], AGENCY_IATA])
    return buf.getvalue().encode("utf-8")


def check_against_day4_rules(name, body):
    """The same rule engine and rules file the m4 Lambda runs: every row must land in validated/ (no flags)."""
    sys.path.insert(0, str(DAY4))
    import validator
    rules_path = DAY4_RULES if DAY4_RULES.exists() else DAY4_RULES_GIVEN
    file_rules, rules, _ = validator.load_rules(rules_path)
    ref, _ = validator.load_ref(DAY4 / "rules" / "ref")
    reader = csv.DictReader(io.StringIO(body.decode("utf-8"), newline=""))
    rows = list(reader)
    file_res, results = validator.classify(validator.business_date(name), reader.fieldnames, rows, file_rules, rules, ref)
    if file_res["route"] != "accepted":
        raise FlowError(f"step 1: {name} rejected as a whole file ({file_res['reason']}, {file_res['rule']})")
    bad = [f"line {r['line']} {r['route']} {r['reason']} {r['rule']}" for r in results if r["route"] != "validated"]
    if bad:
        raise FlowError(f"step 1: {len(bad)} row(s) would not validate: " + "; ".join(bad))
    return len(rows), rules_path.relative_to(ROOT).as_posix()


# ---------------------------------------------------------------- step 6: the cancellation events
def event_for(t, run, now):
    b = BOOKINGS[t]
    return {"event_id": f"evt-{b['pnr']}-{hashlib.sha256(run.encode()).hexdigest()[:8]}",   # unique per run and PNR
            "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"], "ticket_number": t,
            "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def expected(b, now):
    """What the rules and the model card say (day8/model/MODEL_CARD.md), so the trace can be checked. The decider
    asks the real endpoint; this is only the expectation. Money and the high-value check in Decimal, rounded first,
    exactly as decide.py does; float only for the model features (as risk.features) and the score."""
    fam = FAMILY[b["fare_class"]]
    refund, threshold = refund_amount(b), high_value_threshold(b["currency"])
    if refund >= threshold:
        return "MANUAL_REVIEW", "R-HIGHVALUE", None
    departs = datetime.strptime(b["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    hours = max(0.0, (departs - now).total_seconds() / 3600)
    x = {"amount_ratio": round(float(refund / threshold), 4), "log_hours": round(math.log1p(hours), 4),
         "family_business": int(fam == "BUSINESS"), "family_saver": int(fam == "SAVER")}
    s = 1 / (1 + math.exp(-(MODEL["intercept"] + sum(c * x[f] for c, f in zip(MODEL["coef"], MODEL["features"])))))
    bands, score = POLICY["risk_bands"], Decimal(str(s))
    if score >= Decimal(bands["reject_suggested"]):
        return "MANUAL_REVIEW", "R-RISKHIGH", round(s, 3)
    if score >= Decimal(bands["manual_review"]):
        return "MANUAL_REVIEW", "R-RISK", round(s, 3)
    return "APPROVE", f"R-{fam}", round(s, 3)


def validate_events(events):
    import fastjsonschema
    check = fastjsonschema.compile(json.loads(SCHEMA.read_text()))
    for e in events:
        try:
            check(e)
        except fastjsonschema.JsonSchemaValueException as exc:
            raise FlowError(f"step 6: {e['event_id']} fails the event schema ({exc.name})") from None


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except urllib.error.URLError as e:
        raise FlowError(f"step 6: {event['event_id']} not sent ({type(e.reason).__name__})") from None


# ---------------------------------------------------------------- steps 2-5: the estate
def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise FlowError(f"not set: {', '.join(missing)}. Run: source day10/scripts/env.sh <your-id>")
    return [os.environ[n] for n in names]


def wait_for_manifest(s3, bucket, key):
    from botocore.exceptions import ClientError
    deadline = time.time() + MANIFEST_WAIT_S
    while time.time() < deadline:
        try:
            return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") not in ("NoSuchKey", "404", "AccessDenied"):
                raise
        time.sleep(5)
    raise FlowError(f"step 2: no manifest after {MANIFEST_WAIT_S} s at s3://{bucket}/{key} (read $LG4)")


def run_enrich(run):
    import boto3
    cl, td, subnet, sg = need("CL5", "TD5", "SUBNET5", "SG5")
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=cl, taskDefinition=td, launchType="FARGATE", count=1,
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [subnet], "securityGroups": [sg],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures") or not r.get("tasks"):
        raise FlowError(f"step 4: run-task failed: {[f.get('reason') for f in r.get('failures', [])]}")
    arn = r["tasks"][0]["taskArn"]
    print(f"  step 4  task {arn.rsplit('/', 1)[-1]} started; waiting for STOPPED")
    ecs.get_waiter("tasks_stopped").wait(cluster=cl, tasks=[arn],
                                         WaiterConfig={"Delay": 10, "MaxAttempts": TASK_WAIT_S // 10})
    t = ecs.describe_tasks(cluster=cl, tasks=[arn])["tasks"][0]
    code = t["containers"][0].get("exitCode")
    if code != 0:
        raise FlowError(f"step 4: enrich exited {code} ({t.get('stoppedReason')}); read $LG5")
    return arn.rsplit("/", 1)[-1]


def warm_model():
    r = subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise FlowError(f"step 5: warming the model failed: {(r.stdout + r.stderr).strip().splitlines()[-1:]}")
    return (r.stdout.strip().splitlines() or ["warmed"])[-1]


# ---------------------------------------------------------------- the flow
def main():
    ap = argparse.ArgumentParser(description="Day 10 capstone: ticket issue -> batch -> curated -> cancellation -> decision")
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (the correlation prefix for everything)")
    ap.add_argument("--dry-run", action="store_true", help="step 1 and the events only: no AWS call")
    a = ap.parse_args()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    name = f"ticket_issue_AI_{today.isoformat()}_{a.run}.csv"
    RUNS.mkdir(parents=True, exist_ok=True)
    try:
        # 1 booking -> ticket issue
        picked = pick_bookings(a.run, today, set() if a.dry_run else used_tickets(os.environ.get("TICKETS")))
        body = ticket_issue_csv(picked, today)
        n, rules_file = check_against_day4_rules(name, body)
        (RUNS / name).write_bytes(body)
        print(f"  step 1  {name}: {n} tickets, {n} PNRs, all validated by {rules_file}")
        events = [event_for(t, a.run, now) for _, t in picked]
        validate_events(events)
        record = {"run": a.run, "file": name, "business_date": today.isoformat(), "tickets": []}
        for (story, t), e in zip(picked, events):
            decision, rule, score = expected(BOOKINGS[t], now)
            record["tickets"].append({"story": story, "pnr": e["pnr"], "ticket_number": t, "event_id": e["event_id"],
                                      "correlation_id": f"{a.run}-{e['pnr']}", "expect_decision": decision,
                                      "expect_rule": rule, "model_score_expected": score})
        (RUNS / f"{a.run}.json").write_text(json.dumps(record, indent=1) + "\n")
        if a.dry_run:
            for tk in record["tickets"]:
                print(f"          {tk['story']:<9} {tk['pnr']} {tk['ticket_number']} {tk['event_id']:<20} "
                      f"expect {tk['expect_decision']} {tk['expect_rule']}")
            print(f"dry run: {len(events)} events pass the schema; nothing sent  ->  day10/runs/{a.run}.json")
            return 0

        import boto3
        b4, b5, api, key = need("B4", "B5", "API", "KEY")
        s3 = boto3.client("s3")
        # 2 Module 4
        s3.put_object(Bucket=b4, Key=f"raw/{name}", Body=body, ContentType="text/csv",
                      Metadata={"correlation-id": f"{a.run}-batch"})
        mkey = f"manifests/business_date={today.isoformat()}/{name}.manifest.json"
        m = wait_for_manifest(s3, b4, mkey)
        if not (m.get("balanced") and m.get("validated") == n and m.get("rows_in") == n):
            raise FlowError(f"step 2: manifest not as expected: rows_in {m.get('rows_in')}, validated "
                            f"{m.get('validated')}, quarantined {m.get('quarantined')}, balanced {m.get('balanced')}")
        print(f"  step 2  s3://{b4}/raw/{name} -> manifest: {m['rows_in']} in, {m['validated']} validated, balanced")
        # 3 wire 4 -> 5
        vkey = f"validated/business_date={today.isoformat()}/{name}"
        s3.copy_object(Bucket=b5, Key=vkey, CopySource={"Bucket": b4, "Key": vkey},
                       Metadata={"correlation-id": f"{a.run}-batch"}, MetadataDirective="REPLACE")
        print(f"  step 3  s3://{b4}/{vkey} -> s3://{b5}/{vkey}")
        # 4 Module 5
        task = run_enrich(a.run)
        print(f"  step 4  enrich task {task}: STOPPED, exit 0")
        # 5 warm the model
        print(f"  step 5  {warm_model()}")
        # 6 Modules 6-8
        codes = {}
        for tk, e in zip(record["tickets"], events):
            code = post(api, key, tk["correlation_id"], e)
            tk["http"] = code
            codes[code] = codes.get(code, 0) + 1
            print(f"  step 6  {code}  {e['event_id']:<20} {tk['correlation_id']:<30} expect {tk['expect_decision']} "
                  f"{tk['expect_rule']}")
        (RUNS / f"{a.run}.json").write_text(json.dumps(record, indent=1) + "\n")
        if set(codes) - {200, 202}:
            raise FlowError(f"step 6: not every cancellation was accepted: {codes}")
        print(f"run {a.run}: {n} tickets issued, batch + enrich done, {sum(codes.values())} cancellations accepted"
              f"  ->  day10/runs/{a.run}.json")
        print(f"trace:   python3 day9/scripts/insights.py trace 30 --run {a.run}")
        return 0
    except FlowError as e:
        print(f"FAILED  {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
