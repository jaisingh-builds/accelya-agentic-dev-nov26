#!/usr/bin/env python3
"""Day 10 capstone, Lab 1: one real flow through the whole estate, booking -> ticket issue -> curated -> cancellation -> decision.

    source day10/scripts/env.sh $L
    python3 day10/capstone/capstone_flow.py --run $L-d10-001            # the whole flow
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --dry-run  # build + validate the file locally, no AWS writes

Scope, said out loud: the booking is SEEDED from day8/src/decider/ref/bookings.json (no booking events on a queue);
settlement is PROJECTED later, in Athena (day10/capstone/sql/). Everything in between runs for real:

  1  booking -> ticket issue   6 airline-AI bookings -> ticket_issue_AI_<date>_<run>.csv, checked with the Module 4 rules
  2  Module 4                  upload to s3://$B4/raw/ (metadata correlation-id=<run>-batch), wait for the manifest
  3  wire 4 -> 5               copy the validated/ file from $B4 to $B5
  4  Module 5                  one Fargate enrich task (CORRELATION_ID=<run>-job), wait for STOPPED, exit code 0
  5  warm the model            only when the endpoint exists (otherwise the decider answers R-NOMODEL by design)
  6  Modules 6-8               POST one cancellation per ticket (x-api-key, X-Correlation-Id: <run>-<PNR>), wait for the queue to drain

Output is identifiers and counts only: no fares, names or e-mail addresses are printed or logged (AGENTS.md).
The run record (event ids, PNRs, tickets) goes to day10/capstone/runs/<run>/run.json, which git ignores.
"""
import argparse
import csv
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day4" / "src" / "processor"))
from validator import classify, load_ref, load_rules  # noqa: E402  (the Module 4 rules, used as given)

BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
POLICY = json.loads((ROOT / "day8/src/decider/ref/policy.json").read_text())
RULES = json.loads((ROOT / "day8/src/decider/ref/refund_rules.json").read_text())
RULES_DIR = ROOT / "day4" / "src" / "processor" / "rules"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency", "agency_iata"]
RUN_ID = re.compile(r"^[A-Za-z0-9-]{3,30}$")
N_TICKETS = 6
AGENCY_IATA = "12345678"                      # synthetic agency number (8 digits, R-09)


def need(*names):
    missing = [n for n in names if os.environ.get(n, "").lower() in ("", "none")]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id> (is the estate deployed?)")


def used_tickets(table):
    """Ticket numbers the decider already holds state for: never reuse one (a second cancellation would be R-DECIDED)."""
    import boto3
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def pick_bookings(run, today, used):
    """6 airline-AI bookings, INR, departing 14+ days out (a normal refund window), distinct PNRs.
    Five modest fares (below the high-value threshold even at 100 %), plus ONE high fare: that one becomes MANUAL_REVIEW."""
    threshold = Decimal(POLICY["high_value_threshold"]["INR"])
    horizon = (today + timedelta(days=14)).isoformat()
    pool = [(t, b) for t, b in sorted(BOOKINGS.items())
            if b["airline_code"] == "AI" and b["currency"] == "INR" and b["journey_date"] >= horizon and t not in used]
    rnd = random.Random(run)
    rnd.shuffle(pool)
    full = set(RULES["fare_families"]["FLEX"]) | set(RULES["fare_families"]["BUSINESS"])     # refunded at 100 %
    high = [(t, b) for t, b in pool if Decimal(b["fare_amount"]) >= threshold and b["fare_class"] in full]
    low = [(t, b) for t, b in pool if Decimal(b["fare_amount"]) < threshold * Decimal("0.8")]
    picks, pnrs = [], set()
    for t, b in (high[:1] + low):
        if b["pnr"] not in pnrs:
            picks.append((t, b))
            pnrs.add(b["pnr"])
        if len(picks) == N_TICKETS:
            break
    if len(picks) < N_TICKETS or not (high and picks[0] == high[0]):
        sys.exit("not enough unused airline-AI bookings (need 5 modest + 1 high-value, departing 14+ days out)")
    return picks


def build_csv(picks, today):
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    w.writerow(COLUMNS)
    for t, b in picks:
        w.writerow([b["pnr"], t, b["airline_code"], b["fare_class"], b["od_pair"], today.isoformat(),
                    b["fare_amount"], b["currency"], AGENCY_IATA])
    return out.getvalue()


def check_rules(text, today):
    """The Module 4 rules, run locally BEFORE upload: every row must be 'validated' (not flagged, quarantined, skipped)."""
    file_rules, rules, _ = load_rules(RULES_DIR / "validation_rules.json")
    ref, _ = load_ref(RULES_DIR / "ref")
    rows = list(csv.DictReader(io.StringIO(text)))
    file_res, results = classify(today, COLUMNS, rows, file_rules, rules, ref)
    bad = [(r["line"], r["rule"] or r["reason"]) for r in results if r["route"] != "validated"]
    if file_res["route"] != "accepted" or bad:
        sys.exit(f"local validation failed: file={file_res['route']} rows={bad}")
    return len(rows)


def cancellation(run, ticket, b, now):
    return {"event_id": f"evt-{run}-{b['pnr']}", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
            "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ")}


def step(n, text):
    print(f"  [{n}] {text}", flush=True)


def wait_manifest(s3, bucket, key, seconds=150):
    from botocore.exceptions import ClientError
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
        except ClientError as e:
            if e.response["Error"]["Code"] not in ("NoSuchKey", "404"):
                raise
        time.sleep(4)
    sys.exit(f"no manifest at s3://{bucket}/{key} after {seconds}s: look at the processor log and DLQ ({os.environ.get('DLQ4')})")


def run_job(run):
    import boto3
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE",
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                                   "securityGroups": [os.environ["SG5"]],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures"):
        sys.exit(f"run-task failed: {r['failures'][0].get('reason')}")
    arn = r["tasks"][0]["taskArn"]
    ecs.get_waiter("tasks_stopped").wait(cluster=os.environ["CL5"], tasks=[arn], WaiterConfig={"Delay": 6, "MaxAttempts": 50})
    task = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[arn])["tasks"][0]
    return arn.rsplit("/", 1)[-1], task["containers"][0].get("exitCode")


def post(event, run):
    req = urllib.request.Request(os.environ["API"], data=json.dumps(event).encode(), method="POST", headers={
        "Content-Type": "application/json", "x-api-key": os.environ["KEY"], "X-Correlation-Id": f"{run}-{event['pnr']}"})
    for _ in (1, 2):                                     # one retry: a laptop network can drop a TLS handshake
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, TimeoutError):
            continue
    return "network error"


def wait_queue_drained(seconds=240):
    import boto3
    sqs, quiet, end = boto3.client("sqs"), 0, time.monotonic() + seconds
    while time.monotonic() < end:
        a = sqs.get_queue_attributes(QueueUrl=os.environ["Q"], AttributeNames=[
            "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        quiet = quiet + 1 if a["ApproximateNumberOfMessages"] == "0" and a["ApproximateNumberOfMessagesNotVisible"] == "0" else 0
        if quiet >= 3:
            return True
        time.sleep(5)
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (also the correlation_id prefix)")
    ap.add_argument("--dry-run", action="store_true", help="build and validate the file locally; touch nothing in AWS")
    a = ap.parse_args()
    if not RUN_ID.match(a.run):
        sys.exit("run id: 3-30 letters, digits or hyphens")
    now = datetime.now(timezone.utc)
    today = now.date()

    used = set() if a.dry_run else (need("TICKETS") or used_tickets(os.environ["TICKETS"]))
    picks = pick_bookings(a.run, today, used)
    text = build_csv(picks, today)
    name = f"ticket_issue_AI_{today.isoformat()}_{a.run}.csv"
    rows_ok = check_rules(text, today)
    out_dir = ROOT / "day10" / "capstone" / "runs" / a.run
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / name).write_text(text)
    step(1, f"booking -> ticket issue: {len(picks)} bookings, {rows_ok}/{len(picks)} rows pass the Module 4 rules, file {name}")
    if a.dry_run:
        print("dry run: nothing sent to AWS")
        return 0

    need("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "Q")
    import boto3
    s3 = boto3.client("s3")
    raw_key = f"raw/{name}"
    s3.put_object(Bucket=os.environ["B4"], Key=raw_key, Body=text.encode(), ContentType="text/csv",
                  Metadata={"correlation-id": f"{a.run}-batch"})
    manifest = wait_manifest(s3, os.environ["B4"], f"manifests/business_date={today.isoformat()}/{name}.manifest.json")
    step(2, f"Module 4: manifest found, route={manifest.get('file_route')} validated={manifest.get('validated')} "
            f"flagged={manifest.get('flagged')} (correlation {a.run}-batch)")
    if manifest.get("file_route") != "accepted" or manifest.get("validated") != len(picks):
        sys.exit("Module 4 did not validate all rows: read the processor log and the quarantine/ prefix before going on")

    vkey = f"validated/business_date={today.isoformat()}/{name}"
    s3.copy_object(Bucket=os.environ["B5"], Key=vkey, CopySource={"Bucket": os.environ["B4"], "Key": vkey},
                   MetadataDirective="COPY")
    step(3, f"wire 4 -> 5: copied {vkey} to the Module 5 bucket")

    task, code = run_job(a.run)
    step(4, f"Module 5: enrich task {task} stopped, exit code {code} (correlation {a.run}-job)")
    if code != 0:
        sys.exit("enrich job did not exit 0: read /ecs/accelya-m5-<id>-enrich before going on")

    if os.environ.get("EP", "").lower() not in ("", "none"):
        subprocess.run([sys.executable, str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"], check=False)
        step(5, "model warmed")
    else:
        step(5, "no model endpoint in this estate: every APPROVE the decider would score becomes R-NOMODEL (held for review)")

    events, codes = [], {}
    for t, b in picks:
        ev = cancellation(a.run, t, b, now)
        c = post(ev, a.run)
        codes[c] = codes.get(c, 0) + 1
        events.append({"event_id": ev["event_id"], "pnr": b["pnr"], "ticket_number": t})
    step(6, f"Modules 6-8: {len(events)} cancellations via the API: " + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items(), key=str)))
    drained = wait_queue_drained()
    print(f"      queue drained: {drained}  (decisions reach S3 through Firehose after about 1-5 minutes)")

    (out_dir / "run.json").write_text(json.dumps({"run": a.run, "file": name, "events": events,
                                                  "sent_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}, indent=2))
    print(f"run record: day10/capstone/runs/{a.run}/run.json")
    print(f"next: python3 day9/scripts/insights.py trace 30 --run {a.run}   then the queries in day10/capstone/sql/")
    return 0 if set(codes) == {200} else 1


if __name__ == "__main__":
    sys.exit(main())
