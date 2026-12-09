#!/usr/bin/env python3
"""One round of normal business through the whole estate, so the dashboard and the alarms have something to show.

    python3 day9/scripts/traffic.py --run $L-d9-001              (after source day9/scripts/env.sh <id>)
    python3 day9/scripts/traffic.py --run $L-d9-002 --rounds 3   (3 waves of events, 45 s apart: about 2 minutes)
The first round:
  events     8 cancellations through YOUR API (fresh tickets, 10 days before departure: scored by the model)
  batch      the Day 3 ticket-issue file into s3://$B4/raw/ (the processor runs; a repeat is a logged no-op)
  container  one enrich task on the cluster (no wait: it stops on its own in about a minute)
Later rounds send events only. A ticket is never sent twice (day9/runs/.sent remembers them, so a stuck queue
can't make the next run reuse one). Correlation ids start with the run id, so Logs Insights can follow this round end to end.
"""
import argparse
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
BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
BATCH_FILE = ROOT / "day3/data/ticket_issue_AI_2026-11-25.csv"
SENT = ROOT / "day9" / "runs" / ".sent"


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day9/scripts/env.sh <your-id> (estate deployed?)")


def used_tickets(table):
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def cancellation(ticket):
    b = BOOKINGS[ticket]
    departs = datetime.strptime(b["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return {"event_id": f"evt-{b['pnr']}-01", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": (departs - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}


def events(run, n):
    used = used_tickets(os.environ["TICKETS"]) | (set(SENT.read_text().split()) if SENT.exists() else set())
    pnrs = {BOOKINGS[t]["pnr"] for t in used}
    free = sorted(t for t, b in BOOKINGS.items() if t not in used and b["pnr"] not in pnrs)
    rnd = random.Random(run)
    picks, seen = [], set()
    for t in rnd.sample(free, len(free)):
        if BOOKINGS[t]["pnr"] not in seen:
            picks.append(t)
            seen.add(BOOKINGS[t]["pnr"])
        if len(picks) == n:
            break
    codes = {}
    SENT.parent.mkdir(parents=True, exist_ok=True)
    with SENT.open("a") as f:
        f.write("".join(t + "\n" for t in picks))
    for t in picks:
        ev = cancellation(t)
        req = urllib.request.Request(os.environ["API"], data=json.dumps(ev).encode(), method="POST", headers={
            "Content-Type": "application/json", "x-api-key": os.environ["KEY"], "X-Correlation-Id": f"{run}-{ev['pnr']}"})
        code = None
        for attempt in (1, 2):                     # one retry: a laptop's network can drop a TLS handshake
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    code = r.status
                break
            except urllib.error.HTTPError as e:
                code = e.code
                break
            except (urllib.error.URLError, TimeoutError) as e:
                code = f"network error ({type(getattr(e, 'reason', e)).__name__})"
        codes[code] = codes.get(code, 0) + 1
    return len(picks), codes


def batch(run):
    boto3.client("s3").upload_file(str(BATCH_FILE), os.environ["B4"], f"raw/{BATCH_FILE.name}",
                                   ExtraArgs={"Metadata": {"correlation-id": f"{run}-batch"}})
    return f"s3://{os.environ['B4']}/raw/{BATCH_FILE.name}"


def container(run):
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE",
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                                   "securityGroups": [os.environ["SG5"]],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures"):
        return f"run-task failed: {r['failures'][0].get('reason')}"
    return r["tasks"][0]["taskArn"].rsplit("/", 1)[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d9-001 (the correlation prefix)")
    ap.add_argument("--events", type=int, default=8)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--gap", type=int, default=45, help="seconds between rounds")
    a = ap.parse_args()
    need("API", "KEY", "TICKETS", "B4", "CL5", "TD5", "SUBNET5", "SG5")
    for i in range(a.rounds):
        if i:
            time.sleep(a.gap)
        n, codes = events(a.run if i == 0 else f"{a.run}-r{i + 1}", a.events)
        print(f"  events     {n} cancellations via the API: " + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items(), key=lambda kv: str(kv[0])))
              + (f"  (round {i + 1}/{a.rounds})" if a.rounds > 1 else ""), flush=True)
        if i == 0:
            print(f"  batch      {batch(a.run)}  (correlation {a.run}-batch)")
            print(f"  container  task {container(a.run)}  (correlation {a.run}-job)", flush=True)
    print(f"run {a.run}: sent at {datetime.now(timezone.utc).strftime('%H:%M:%SZ')}. Dashboard: give it 2-3 minutes.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
