#!/usr/bin/env python3
"""Lab 1: one capstone run, booking -> ticket issue -> curated -> cancellation -> refund decision. The pre-wired path.

    python3 day10/scripts/capstone_flow.py --run $L-d10-001            (after source day10/scripts/env.sh <your-id>)
    python3 day10/scripts/capstone_flow.py --run $L-d10-001 --pnrs 6   (how many bookings; default 6)

What it does, in order. Every step carries a correlation_id that STARTS with the run id, so one Logs Insights query
over the three log groups traces the whole run (day9/scripts/insights.py trace 30 --run <run>):
  1. booking -> ticket issue   picks N bookings from the decider's reference data (day8/src/decider/ref/bookings.json),
                               the same PNRs and ticket numbers the decider will later look up, and writes them as an
                               airline ticket-issue file: ticket_issue_AI_<today>_<run>.csv (the Day 3 format)
  2. batch (Module 4)          uploads it to s3://$B4/raw/  (correlation <run>-batch) and waits for its manifest
  3. 4 -> 5 wiring             copies the processor's validated/ output to the container job's input prefix in $B5
  4. container (Module 5)      runs the enrich task (correlation <run>-job) and waits for it to stop: exit 0 expected
  5. cancellation (Modules 6-8) warms the endpoint (Day 8's --warm), then posts one cancellation per PNR to the API
                               (correlation <run>-<PNR>): rules, model, decision
Writes day10/runs/<run>/flow.json (the PNRs, tickets and event ids) for snapshot.py and replay.py.
Each run uses bookings no earlier run used (the ticket-state table and day10/runs/.sent are checked).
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
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
import validator  # noqa: E402  (the Module 3/4 rules: only bookings that pass them are used)

BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
RULES = ROOT / "day4/src/processor/rules/validation_rules.json"
REF = ROOT / "day4/src/processor/rules/ref"
RUNS = ROOT / "day10" / "runs"
SENT = RUNS / ".sent"
HEADER = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency", "agency_iata"]
AGENCY = "14300011"                       # synthetic IATA agency number (8 digits)


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        sys.exit(f"not set: {', '.join(missing)}. source day10/scripts/env.sh <your-id> first")


def used_tickets():
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=os.environ["TICKETS"], ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            break
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    for f in (SENT, ROOT / "day9" / "runs" / ".sent"):
        if f.exists():
            out |= set(f.read_text().split())
    return out


def row(ticket, day):
    b = BOOKINGS[ticket]
    return {"pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "issue_date": day.isoformat(), "fare_amount": b["fare_amount"],
            "currency": b["currency"], "agency_iata": AGENCY}


def pick(run, n, day):
    """N bookings of one airline (AI), unused, one ticket per PNR, that pass the Module 4 rules for today's file.
    The first one is a high-value fare (at or above the policy's INR threshold) when one is left, so every run has a
    MANUAL_REVIEW to follow through settlement (it adjusts nothing until a person decides)."""
    used = used_tickets()
    used_pnrs = {BOOKINGS[t]["pnr"] for t in used if t in BOOKINGS}
    free = sorted(t for t, b in BOOKINGS.items()
                  if b["airline_code"] == "AI" and t not in used and b["pnr"] not in used_pnrs)
    file_rules, rules, _ = validator.load_rules(RULES)
    ref, _ = validator.load_ref(REF)
    rows = [row(t, day) for t in free]
    _, results = validator.classify(day, HEADER, rows, file_rules, rules, ref)
    ok = [rows[i]["ticket_number"] for i, r in enumerate(results) if r["route"] == "validated"]
    picks, seen = [], set()
    limit = float(POLICY.get("high_value_threshold", {}).get("INR", "50000.00"))
    high = sorted(t for t in ok if float(BOOKINGS[t]["fare_amount"]) >= limit and BOOKINGS[t]["fare_class"] in "YBMJCD")  # full-refund classes
    if high and n > 1:
        first = random.Random(run).choice(high)
        picks.append(first)
        seen.add(BOOKINGS[first]["pnr"])
    for t in random.Random(run).sample(ok, len(ok)):
        if BOOKINGS[t]["pnr"] not in seen:
            picks.append(t)
            seen.add(BOOKINGS[t]["pnr"])
        if len(picks) == n:
            return picks
    sys.exit(f"only {len(picks)} unused bookings left that pass the rules; ask for --pnrs {len(picks)}")


def cancellation(ticket):
    b = BOOKINGS[ticket]
    departs = datetime.strptime(b["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return {"event_id": f"evt-{b['pnr']}-01", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": (departs - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}


def post(event, cid):
    req = urllib.request.Request(os.environ["API"], data=json.dumps(event).encode(), method="POST", headers={
        "Content-Type": "application/json", "x-api-key": os.environ["KEY"], "X-Correlation-Id": cid})
    for _ in (1, 2):                                      # one retry: a laptop's network can drop a TLS handshake
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"network error ({type(getattr(e, 'reason', e)).__name__})"
    return last


def wait_manifest(s3, key, cid, seconds=120):
    for _ in range(seconds // 5):
        try:
            m = json.loads(s3.get_object(Bucket=os.environ["B4"], Key=key)["Body"].read())
            if m.get("correlation_id") == cid:
                return m
        except s3.exceptions.NoSuchKey:
            pass
        time.sleep(5)
    return None


def run_task(run):
    ecs = boto3.client("ecs")
    resp = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE", count=1,
                        networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                                      "securityGroups": [os.environ["SG5"]],
                                                                      "assignPublicIp": "ENABLED"}},
                        overrides={"containerOverrides": [{"name": "enrich", "environment": [
                            {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if resp.get("failures"):
        return None, f"run_task failed: {resp['failures'][0].get('reason')}"
    arn = resp["tasks"][0]["taskArn"]
    for _ in range(60):                                   # up to 5 minutes; Fargate start + the job ~ 1-2 min
        t = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[arn])["tasks"][0]
        if t["lastStatus"] == "STOPPED":
            codes = [c.get("exitCode") for c in t.get("containers", [])]
            return arn.rsplit("/", 1)[-1], f"exit {codes[0] if codes else '?'} ({t.get('stoppedReason', '')})"
        time.sleep(5)
    return arn.rsplit("/", 1)[-1], "still running after 5 minutes"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--pnrs", type=int, default=6)
    a = ap.parse_args()
    need("L", "B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "TICKETS")
    s3 = boto3.client("s3")
    day = datetime.now(timezone.utc).date()
    name = f"ticket_issue_AI_{day.isoformat()}_{a.run}.csv"           # one file per run: runs never overwrite each other
    out = RUNS / a.run
    out.mkdir(parents=True, exist_ok=True)

    # 1. booking -> ticket issue
    tickets = pick(a.run, a.pnrs, day)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=HEADER, lineterminator="\n")
    w.writeheader()
    w.writerows(row(t, day) for t in tickets)
    (out / name).write_text(buf.getvalue())
    SENT.parent.mkdir(parents=True, exist_ok=True)
    with SENT.open("a") as f:
        f.write("".join(t + "\n" for t in tickets))
    print(f"  booking      {len(tickets)} bookings -> {name}: " + ", ".join(BOOKINGS[t]["pnr"] for t in tickets), flush=True)

    # 2. batch (Module 4)
    s3.put_object(Bucket=os.environ["B4"], Key=f"raw/{name}", Body=buf.getvalue().encode(), ContentType="text/csv",
                  Metadata={"correlation-id": f"{a.run}-batch"})
    m = wait_manifest(s3, f"manifests/business_date={day.isoformat()}/{name}.manifest.json", f"{a.run}-batch")
    if not m:
        sys.exit("  batch        no manifest for this run after 2 minutes: insights.py errors 10, then the processor DLQ")
    print(f"  batch        {m.get('file_route')}: validated {m.get('validated')}, flagged {m.get('flagged')} "
          f"(correlation {a.run}-batch)", flush=True)

    # 3. 4 -> 5: the processor's validated output becomes the enrich job's input
    vkey = f"validated/business_date={day.isoformat()}/{name}"
    s3.copy_object(Bucket=os.environ["B5"], Key=vkey, CopySource={"Bucket": os.environ["B4"], "Key": vkey},
                   MetadataDirective="REPLACE", Metadata={"correlation-id": f"{a.run}-batch"}, ContentType="text/csv")
    print(f"  wire 4 -> 5  s3://{os.environ['B4']}/{vkey} -> s3://{os.environ['B5']}/{vkey}", flush=True)

    # 4. container (Module 5)
    task, status = run_task(a.run)
    print(f"  container    task {task}: {status} (correlation {a.run}-job)", flush=True)

    # 5. cancellations (Modules 6-8). Wake the endpoint first: after an idle spell its cold start (5-8 s) outlasts the
    #    decider's 2 s read timeout and every APPROVE would fall back to R-NOMODEL (Day 8). Day 8's own warm-up does it.
    warm = subprocess.run([sys.executable, str(ROOT / "day8/scripts/invoke_model.py"), "--warm"], capture_output=True, text=True)
    print("  warm-up      endpoint " + ("warmed (Day 8 invoke_model.py --warm)" if warm.returncode == 0
                                      else f"warm-up failed (exit {warm.returncode}): expect R-NOMODEL"), flush=True)
    codes, events = {}, []
    for t in tickets:
        ev = cancellation(t)
        c = post(ev, f"{a.run}-{ev['pnr']}")
        codes[c] = codes.get(c, 0) + 1
        events.append({"pnr": ev["pnr"], "ticket_number": t, "event_id": ev["event_id"],
                       "fare_amount": ev["fare_amount"], "currency": ev["currency"], "fare_class": ev["fare_class"]})
    print("  cancel       " + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items(), key=lambda kv: str(kv[0])))
          + f"  (correlation {a.run}-<PNR>)", flush=True)

    (out / "flow.json").write_text(json.dumps({"run": a.run, "business_date": day.isoformat(), "file": name,
                                               "task": task, "events": events}, indent=1))
    print(f"run {a.run}: sent at {datetime.now(timezone.utc).strftime('%H:%M:%SZ')}. "
          f"Decisions reach S3 about 60-90 s later. Wrote day10/runs/{a.run}/flow.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
