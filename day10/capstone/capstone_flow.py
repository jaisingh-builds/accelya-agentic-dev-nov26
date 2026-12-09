#!/usr/bin/env python3
"""Lab 1 (R1 + R2): one run through the whole estate, ticket issue -> curated -> cancellation -> decision.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/capstone_flow.py --run $L-d10-001             # the whole flow
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --plan-only # pick + validate locally, touch no AWS state

Steps (each one is safe to re-run; the plan is written ONCE to day10/capstone/runs/<run>.json and re-used, so a
re-run sends byte-identical events: a regenerated cancellation_timestamp would change the payload hash and turn a
harmless redelivery into an R-CONFLICT):
  1 plan      6 AI bookings from the decider's ref data, one per story, unused (not in $TICKETS, PNR not touched
              before), journey >= 3 days out. Rows checked against day4's validation_rules.json with the REAL
              validator; expected decision computed with the REAL decide() (Module 8 band from the model card).
  2 module 4  raw/ticket_issue_AI_<today>_<run>.csv, metadata correlation-id=<run>-batch; wait for the manifest,
              require accepted + balanced + 6 validated.
  3 wire 4->5 copy validated/business_date=<today>/<file> from $B4 to the same key in $B5.
  4 module 5  enrich task on Fargate, CORRELATION_ID=<run>-job; wait for STOPPED, require exit 0 and a balanced
              curated manifest.
  5 warm      day8/scripts/invoke_model.py --warm (a cold endpoint gives R-NOMODEL).
  6 m6-8      one cancellation per ticket to $API, X-Correlation-Id <run>-<PNR>, event_id <run>-<PNR>.
  7 outcomes  wait until the decider log has a terminal line for every <run>-<PNR>; print expected vs actual.
Prints identifiers, counts and decisions only: no fares, no refunds (docs/LOGGING_CONTRACT.md spirit).
"""
import argparse
import csv
import io
import json
import math
import os
import random
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import boto3
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[2]
RUNS = Path(__file__).resolve().parent / "runs"
sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
sys.path.insert(0, str(ROOT / "day8" / "src" / "decider"))
from validator import classify, load_ref as load_day4_ref, load_rules  # noqa: E402
from decide import decide  # noqa: E402
import risk  # noqa: E402
from ref_data import load_ref as load_decider_ref  # noqa: E402

DECIDER_REF = load_decider_ref(ROOT / "day8" / "src" / "decider" / "ref")
BOOKINGS = DECIDER_REF.bookings
MODEL = json.loads((ROOT / "day8" / "model" / "model.json").read_text())
HEADER = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
          "agency_iata"]
AGENCY_IATA = "99999901"                              # synthetic 8-digit agency (R-09)
FAMILY = {c: f for f, cs in DECIDER_REF.rules["fare_families"].items() for c in cs}
TERMINAL = {"refund.decided", "refund.duplicate_skipped", "refund.reemitted", "refund.conflict",
            "event.rejected", "event.dead_lettering"}
ENV = ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "LG", "TICKETS", "EP")

# story -> (predicate on the booking, overrides on the event). One high value gives a MANUAL_REVIEW to follow.
STORIES = [
    ("flex",      lambda b: FAMILY.get(b["fare_class"]) == "FLEX" and float(b["fare_amount"]) <= 12000, {}),
    ("flex2",     lambda b: FAMILY.get(b["fare_class"]) == "FLEX" and float(b["fare_amount"]) <= 20000, {}),
    ("saver",     lambda b: FAMILY.get(b["fare_class"]) == "SAVER", {}),
    ("business",  lambda b: FAMILY.get(b["fare_class"]) == "BUSINESS" and 36000 <= float(b["fare_amount"]) <= 49500, {}),
    ("highvalue", lambda b: FAMILY.get(b["fare_class"]) == "BUSINESS" and float(b["fare_amount"]) >= 55000, {}),
    ("noshow",    lambda b: FAMILY.get(b["fare_class"]) == "SAVER", {"no_show_flag": True}),
]


def decider_log_group():
    """The decider's log group, from L (the template's name). Not $LG: Git Bash rewrites a value starting with '/'
    into a Windows path (C:/Program Files/Git/aws/...) when it starts a Windows python."""
    if os.environ.get("L"):
        return f"/aws/lambda/accelya-m8-{os.environ['L']}-refund-decider"
    lg = os.environ.get("LG", "")
    return lg[lg.find("/aws/"):] if "/aws/" in lg else lg


def say(step, msg):
    print(f"[{step}] {msg}", flush=True)


def need_env():
    missing = [n for n in ENV if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id> (estate deployed?)")


# ---------------------------------------------------------------- 1 plan
def used_tickets():
    """Tickets the estate has already seen: ticket-state table, Day 9 traffic, earlier capstone runs."""
    out, kw, ddb = set(), {}, boto3.client("dynamodb")
    while True:
        page = ddb.scan(TableName=os.environ["TICKETS"], ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    sent = ROOT / "day9" / "runs" / ".sent"
    if sent.exists():
        out |= set(sent.read_text().split())
    for f in RUNS.glob("*.json"):
        try:
            out |= {t["ticket_number"] for t in json.loads(f.read_text()).get("tickets", [])}
        except (ValueError, KeyError):
            continue
    return out


def csv_row(ticket, today):
    b = BOOKINGS[ticket]
    return {"pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "issue_date": today.isoformat(), "fare_amount": b["fare_amount"],
            "currency": b["currency"], "agency_iata": AGENCY_IATA}


def passes_day4(rows, today):
    """Run the rows through the real Module 4 validator. Returns {ticket_number: route}."""
    file_rules, rules, _ = load_rules(ROOT / "day4" / "src" / "processor" / "rules" / "validation_rules.json")
    ref, _ = load_day4_ref(ROOT / "day4" / "src" / "processor" / "rules" / "ref")
    file_res, results = classify(today, HEADER, rows, file_rules, rules, ref)
    if file_res["route"] != "accepted":
        sys.exit(f"the file would be quarantined: {file_res}")
    return {row["ticket_number"]: res["route"] + (f" {res['rule']}" if res["rule"] else "")
            for row, res in zip(rows, results)}


def band(score):
    bands = DECIDER_REF.policy["risk_bands"]
    return ("auto_approve" if score < float(bands["manual_review"]) else
            "manual_review" if score < float(bands["reject_suggested"]) else "reject_suggested")


def expected(event, booking):
    """The real decide() on a fresh ticket; for an APPROVE, the model-card formula's band (the endpoint decides)."""
    d = decide(event, {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}, booking, DECIDER_REF)
    if not risk.should_score(d):
        return d.decision, d.refund_rule_id, "not scored"
    x = risk.features(event, booking, d.refund_amount, DECIDER_REF)
    z = MODEL["intercept"] + sum(c * x[f] for c, f in zip(MODEL["coef"], MODEL["features"]))
    cls = band(1 / (1 + math.exp(-z)))
    if cls == "auto_approve":
        return d.decision, d.refund_rule_id, cls
    return "MANUAL_REVIEW", {"manual_review": "R-RISK", "reject_suggested": "R-RISKHIGH"}[cls], cls


def cancellation(run, ticket, now, overrides):
    b = BOOKINGS[ticket]
    ev = {"event_id": f"{run}-{b['pnr']}", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
          "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
          "od_pair": b["od_pair"], "journey_date": b["journey_date"], "departure_status": "scheduled",
          "no_show_flag": False, "fare_amount": b["fare_amount"], "currency": b["currency"],
          "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}   # no passenger name / email: not needed
    ev.update(overrides)
    return ev


def plan(run, plan_only):
    path = RUNS / f"{run}.json"
    if path.exists():
        say("plan", f"re-using {path.relative_to(ROOT)} (events are byte-identical on a re-run)")
        return json.loads(path.read_text())
    if len(f"{run}-XXXXXX") > 40:
        sys.exit("run id too long: event_id <run>-<PNR> must fit the schema's 40 characters")
    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    used = set() if plan_only and not os.environ.get("TICKETS") else used_tickets()
    pnr_count = {}
    for b in BOOKINGS.values():
        pnr_count[b["pnr"]] = pnr_count.get(b["pnr"], 0) + 1
    used_pnrs = {BOOKINGS[t]["pnr"] for t in used if t in BOOKINGS}
    earliest = (today + timedelta(days=3)).isoformat()
    pool = sorted(t for t, b in BOOKINGS.items()
                  if b["airline_code"] == "AI" and b["currency"] == "INR" and t not in used
                  and b["pnr"] not in used_pnrs and pnr_count[b["pnr"]] == 1     # one ticket per PNR: clean trace
                  and b["journey_date"] >= earliest and b["fare_class"] in FAMILY)
    ok = passes_day4([csv_row(t, today) for t in pool], today)                   # only rows Module 4 accepts
    pool = [t for t in pool if ok[t] == "validated"]
    rnd, picked, tickets = random.Random(run), set(), []
    for story, pred, over in STORIES:
        cands = [t for t in pool if t not in picked and pred(BOOKINGS[t])]
        if not cands:
            sys.exit(f"no unused booking left for story '{story}': ask the trainer for a fresh ticket-state table")
        t = rnd.choice(cands)
        picked.add(t)
        ev = cancellation(run, t, now, over)
        dec, rule, model = expected(ev, BOOKINGS[t])
        tickets.append({"story": story, "pnr": ev["pnr"], "ticket_number": t, "fare_class": ev["fare_class"],
                        "event_id": ev["event_id"], "correlation_id": f"{run}-{ev['pnr']}",
                        "expect": {"decision": dec, "refund_rule_id": rule, "model": model}, "event": ev})
    rows = [csv_row(t["ticket_number"], today) for t in tickets]
    routes = passes_day4(rows, today)
    bad = {k: v for k, v in routes.items() if v != "validated"}
    if bad:
        sys.exit(f"rows would not pass Module 4 cleanly: {bad}")
    name = f"ticket_issue_AI_{today.isoformat()}_{run}.csv"
    p = {"run": run, "business_date": today.isoformat(), "file": name, "created": now.isoformat(),
         "steps": {}, "tickets": tickets}
    if not plan_only:
        RUNS.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(p, indent=1) + "\n")
        say("plan", f"wrote {path.relative_to(ROOT)}")
    return p


def csv_bytes(p):
    buf = io.StringIO(newline="")
    w = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    w.writeheader()
    for t in p["tickets"]:
        w.writerow(csv_row(t["ticket_number"], date.fromisoformat(p["business_date"])))
    return buf.getvalue().encode("utf-8")


def save(p):
    (RUNS / f"{p['run']}.json").write_text(json.dumps(p, indent=1) + "\n")


# ---------------------------------------------------------------- 2 module 4
def module4(p, s3):
    run, name, day = p["run"], p["file"], p["business_date"]
    manifest_key = f"manifests/business_date={day}/{name}.manifest.json"
    try:
        s3.head_object(Bucket=os.environ["B4"], Key=manifest_key)
        say("m4", "manifest already there: file processed on an earlier attempt")
    except ClientError as e:
        if e.response["Error"]["Code"] not in ("404", "NoSuchKey", "NotFound"):
            raise
        local = RUNS / name
        local.write_bytes(csv_bytes(p))
        s3.put_object(Bucket=os.environ["B4"], Key=f"raw/{name}", Body=local.read_bytes(), ContentType="text/csv",
                      Metadata={"correlation-id": f"{run}-batch"})
        say("m4", f"uploaded s3://{os.environ['B4']}/raw/{name}  correlation-id={run}-batch")
        deadline = time.time() + 180
        while True:
            try:
                s3.head_object(Bucket=os.environ["B4"], Key=manifest_key)
                break
            except ClientError:
                if time.time() > deadline:
                    sys.exit(f"no manifest after 180 s: python3 day9/scripts/insights.py trace 10 --run {run}-batch")
                time.sleep(3)
    m = json.loads(s3.get_object(Bucket=os.environ["B4"], Key=manifest_key)["Body"].read())
    say("m4", f"manifest: route={m.get('file_route')} validated={m.get('validated')} flagged={m.get('flagged')} "
              f"quarantined={sum((m.get('quarantined') or {}).values())} balanced={m.get('balanced')}")
    if m.get("file_route") != "accepted" or not m.get("balanced") or m.get("validated") != len(p["tickets"]):
        sys.exit("Module 4 did not accept every row: read the manifest before going on")
    return f"validated/business_date={day}/{name}"


# ---------------------------------------------------------------- 3 wire 4 -> 5
def wire(s3, key):
    s3.copy_object(Bucket=os.environ["B5"], Key=key, CopySource={"Bucket": os.environ["B4"], "Key": key},
                   MetadataDirective="COPY")
    say("4->5", f"copied {key} to s3://{os.environ['B5']}/")


# ---------------------------------------------------------------- 4 module 5
def module5(p, s3):
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE", count=1,
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                                   "securityGroups": [os.environ["SG5"]],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{p['run']}-job"}]}]})
    if r.get("failures") or not r.get("tasks"):
        sys.exit(f"run-task failed: {r.get('failures')}")
    arn = r["tasks"][0]["taskArn"]
    say("m5", f"task {arn.rsplit('/', 1)[-1]} started, CORRELATION_ID={p['run']}-job; waiting for STOPPED")
    ecs.get_waiter("tasks_stopped").wait(cluster=os.environ["CL5"], tasks=[arn],
                                         WaiterConfig={"Delay": 10, "MaxAttempts": 60})
    t = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[arn])["tasks"][0]
    code = next((c.get("exitCode") for c in t["containers"] if c["name"] == "enrich"), None)
    say("m5", f"STOPPED exit={code} reason={t.get('stoppedReason')}")
    if code != 0:
        sys.exit(f"enrich failed: python3 day9/scripts/insights.py trace 15 --run {p['run']}-job")
    m = json.loads(s3.get_object(Bucket=os.environ["B5"], Key="manifests/curated/ticket_issue.manifest.json")["Body"].read())
    say("m5", f"curated manifest: inputs={m.get('inputs')} rows_in={m.get('rows_in')} rows_out={m.get('rows_out')} "
              f"balanced={m.get('balanced')}")
    if not m.get("balanced"):
        sys.exit("curated manifest not balanced")


# ---------------------------------------------------------------- 5 warm
def warm():
    r = subprocess.run([sys.executable, str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"],
                       capture_output=True, text=True, timeout=300)
    say("warm", (r.stdout.strip().splitlines() or ["(no output)"])[-1])
    if r.returncode != 0:
        say("warm", "WARNING: warm-up failed; scored stories may come back R-NOMODEL")


# ---------------------------------------------------------------- 6 modules 6-8
def post(t):
    req = urllib.request.Request(os.environ["API"], data=json.dumps(t["event"]).encode(), method="POST", headers={
        "Content-Type": "application/json", "x-api-key": os.environ["KEY"], "X-Correlation-Id": t["correlation_id"]})
    for attempt in (1, 2, 3):                  # network blips only; the API dedups on event_id, the decider on the hash
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if e.code < 500 or attempt == 3:
                return e.code
        except (urllib.error.URLError, TimeoutError):
            if attempt == 3:
                return "network-error"
        time.sleep(2 * attempt)


# ---------------------------------------------------------------- 7 outcomes
def outcomes(lg, cids, since_ms, timeout_s):
    """Terminal decider log line per correlation_id, from CloudWatch Logs (no Insights lag)."""
    logs, seen, prefix = boto3.client("logs"), {}, os.path.commonprefix(sorted(cids))
    deadline = time.time() + timeout_s
    while True:
        kw = {"logGroupName": lg, "startTime": since_ms, "filterPattern": f'{{ $.correlation_id = "{prefix}*" }}'}
        for page in logs.get_paginator("filter_log_events").paginate(**kw):
            for e in page.get("events", []):
                try:
                    line = json.loads(e["message"])
                except ValueError:
                    continue
                cid, msg = line.get("correlation_id"), line.get("message")
                if cid in cids and msg in TERMINAL:
                    seen.setdefault(cid, []).append({"message": msg, "decision": line.get("decision"),
                                                     "refund_rule_id": line.get("refund_rule_id"),
                                                     "recommendation": line.get("recommendation"), "ts": e["timestamp"]})
        if set(seen) >= set(cids) or time.time() > deadline:
            return seen
        time.sleep(10)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (the correlation prefix)")
    ap.add_argument("--plan-only", action="store_true", help="pick and validate locally, change nothing in AWS")
    ap.add_argument("--repost", action="store_true", help="POST the (same, stored) events again")
    ap.add_argument("--timeout", type=int, default=420, help="seconds to wait for every decision (default 420)")
    a = ap.parse_args()
    if not all(c.isalnum() or c == "-" for c in a.run):
        sys.exit("run id: letters, digits and hyphens only")
    if not a.plan_only:
        need_env()
    p = plan(a.run, a.plan_only)
    for t in p["tickets"]:
        e = t["expect"]
        say("plan", f"{t['story']:<9} {t['pnr']} {t['ticket_number']} class {t['fare_class']}  expect "
                    f"{e['decision']} {e['refund_rule_id']} ({e['model']})")
    if a.plan_only:
        return 0

    s3 = boto3.client("s3")
    key = module4(p, s3)
    wire(s3, key)
    if not p["steps"].get("module5"):
        module5(p, s3)
        p["steps"]["module5"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save(p)
    else:
        say("m5", f"already ran at {p['steps']['module5']} (delete steps.module5 in the run file to run it again)")

    if not p["steps"].get("posted") or a.repost:
        warm()
        started_ms, codes = int(time.time() * 1000), {}
        for t in p["tickets"]:
            code = str(post(t))
            codes[code] = codes.get(code, 0) + 1
        say("m6", f"{len(p['tickets'])} cancellations POSTed: " + ", ".join(f"HTTP {k} x{v}" for k, v in sorted(codes.items())))
        p["steps"]["posted"] = {"at_ms": started_ms, "http": codes}
        save(p)
        if set(codes) != {"200"}:
            say("m6", "WARNING: not every POST was queued; those PNRs will show NO OUTCOME")
    since = p["steps"]["posted"]["at_ms"] - 60_000
    cids = {t["correlation_id"] for t in p["tickets"]}
    say("m8", f"waiting up to {a.timeout} s for {len(cids)} decisions in {decider_log_group()}")
    got = outcomes(decider_log_group(), cids, since, a.timeout)

    ok = 0
    print(f"\n  {'story':<9} {'PNR':<6} {'expected':<28} {'actual (decider log)':<40} match")
    for t in p["tickets"]:
        e, lines = t["expect"], got.get(t["correlation_id"], [])
        first = min(lines, key=lambda x: x["ts"]) if lines else None
        actual = (f"{first['message']} {first['decision'] or ''} {first['refund_rule_id'] or ''}".strip()
                  if first else "NO OUTCOME YET")
        match = bool(first) and (first["decision"], first["refund_rule_id"]) == (e["decision"], e["refund_rule_id"])
        ok += match
        print(f"  {t['story']:<9} {t['pnr']} {e['decision'] + ' ' + e['refund_rule_id']:<28} {actual:<40} "
              f"{'yes' if match else 'NO'}")
    review = next(t for t in p["tickets"] if t["story"] == "highvalue")
    print(f"\nrun {p['run']}: {ok}/{len(p['tickets'])} as expected.  Decisions reach decisions/ after the 60 s "
          f"Firehose buffer.\nNext:  python3 day9/scripts/insights.py trace 30 --run {p['run']}\n"
          f"       python3 day9/scripts/insights.py trace 30 --run {review['correlation_id']}   (the MANUAL_REVIEW)\n"
          f"       python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run {p['run']}")
    return 0 if len(got) == len(cids) else 1


if __name__ == "__main__":
    sys.exit(main())
