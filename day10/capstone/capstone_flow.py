#!/usr/bin/env python3
"""Capstone Lab 1 (R1): one run end to end, booking -> ticket issue -> curated -> cancellation -> decision.

    source day10/scripts/env.sh <id>
    python3 day10/capstone/capstone_flow.py --run <id>-d10-001

Steps (day10/LABS.md, Lab 1):
  1 booking -> ticket issue  6 AI bookings from day8/src/decider/ref/bookings.json (the decider knows them), one of them
                             high-value (predicted R-HIGHVALUE), written as ticket_issue_AI_<today>_<run>.csv with the
                             Module 4 columns; every row checked against day4's validation_rules.json BEFORE upload
  2 Module 4                 upload to s3://$B4/raw/ with metadata correlation-id=<run>-batch, wait for the manifest
  3 wire 4 -> 5              copy the file's validated/ output from $B4 to the same key in $B5
  4 Module 5                 enrich task on $CL5 with CORRELATION_ID=<run>-job, wait for STOPPED, exit 0
  5 warm the model           day8/scripts/invoke_model.py --warm (a cold endpoint gives R-NOMODEL)
  6 Modules 6-8              one cancellation per ticket to $API, X-Correlation-Id <run>-<PNR>, event_id unique per run
Writes day10/runs/<run>.json: the tickets, PNRs, event ids and predicted decisions, for Labs 2 and 3, and
day10/runs/<run>.jsonl: one JSON line per step (ts, step, correlation_id, status, counts) for machines.
Prints identifiers and counts only: no fares, no passenger data.

Safe to run twice: a run id that was already used (its day10/runs/<run>.json or its raw/ file exists) is refused.
Re-running would pick 6 OTHER tickets under the SAME file name; the processor reprocesses a changed file and would
overwrite validated/ (and curated/) of the first run. A new run needs a new run id.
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

import boto3

ROOT = Path(__file__).resolve().parents[2]
DECIDER = ROOT / "day8" / "src" / "decider"
PROCESSOR = ROOT / "day4" / "src" / "processor"
RUNS = ROOT / "day10" / "runs"
sys.path[:0] = [str(DECIDER), str(PROCESSOR)]
import validator  # noqa: E402  (day4: the same rules the processor applies)
from decide import decide  # noqa: E402  (day8: the same pure function the decider runs)
from ref_data import load_ref  # noqa: E402

COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
           "agency_iata"]
AIRLINE = "AI"
AGENCY_IATA = "14100000"          # synthetic 8-digit agency number
TICKETS_PER_RUN = 6
MIN_DAYS_TO_DEPARTURE = 7          # cancel well before departure: departure_status stays "scheduled"
ENV = ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "API", "KEY", "TICKETS", "EP")


def need():
    missing = [n for n in ENV if not os.environ.get(n)]
    if missing:
        sys.exit(f"{', '.join(missing)} not set: source day10/scripts/env.sh <your-id> (estate deployed?)")


def refuse_used_run(s3, b4, run, raw_key):
    """C1: never reuse a run id (the second run would overwrite the first run's validated/ and curated/ data)."""
    if (RUNS / f"{run}.json").exists():
        sys.exit(f"run {run} already exists (day10/runs/{run}.json): use a new run id, e.g. the next -d10-NNN")
    try:
        s3.head_object(Bucket=b4, Key=raw_key)
    except s3.exceptions.ClientError as e:
        if e.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return
        raise
    sys.exit(f"s3://{b4}/{raw_key} already exists: run {run} was used (from another machine?): use a new run id")


class Journal:
    """C2: one JSON line per step in day10/runs/<run>.jsonl, next to the human output. Identifiers and counts only."""

    def __init__(self, run):
        self.run, self.path = run, RUNS / f"{run}.jsonl"

    def step(self, step, correlation_id, status, **counts):
        line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "run": self.run, "step": step,
                "correlation_id": correlation_id, "status": status, **counts}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(line, separators=(",", ":")) + "\n")


def used_tickets(table):
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def cancellation(run, ticket, b, now):
    return {"event_id": f"evt-{run}-{b['pnr']}", "event_type": "cancellation", "schema_version": "1.0",
            "pnr": b["pnr"], "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"],
            "od_pair": b["od_pair"], "journey_date": b["journey_date"], "departure_status": "scheduled",
            "no_show_flag": False, "fare_amount": b["fare_amount"], "currency": b["currency"],
            "cancellation_timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}


# ---------- step 1: bookings -> ticket-issue rows ----------
def predict(ref, ticket, b, run, now):
    fresh = {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}
    d = decide(cancellation(run, ticket, b, now), fresh, b, ref)
    return d.decision, d.refund_rule_id


def pick(run, bookings, used, ref, today, now):
    """6 tickets of distinct, unused PNRs departing >= 7 days out; exactly one predicted R-HIGHVALUE first."""
    used_pnrs = {bookings[t]["pnr"] for t in used if t in bookings}
    cutoff = (today + timedelta(days=MIN_DAYS_TO_DEPARTURE)).isoformat()
    free = sorted(t for t, b in bookings.items()
                  if b["airline_code"] == AIRLINE and t not in used and b["pnr"] not in used_pnrs
                  and b["journey_date"] >= cutoff)
    random.Random(run).shuffle(free)
    high = [t for t in free if predict(ref, t, bookings[t], run, now)[1] == "R-HIGHVALUE"]
    if not high:
        sys.exit("no unused high-value AI booking left: the run would have no MANUAL_REVIEW to follow")
    picks, pnrs = [high[0]], {bookings[high[0]]["pnr"]}
    for t in free:
        if len(picks) == TICKETS_PER_RUN:
            break
        if bookings[t]["pnr"] not in pnrs and t not in high:
            picks.append(t)
            pnrs.add(bookings[t]["pnr"])
    if len(picks) < TICKETS_PER_RUN:
        sys.exit(f"only {len(picks)} unused AI bookings left (need {TICKETS_PER_RUN})")
    return picks


def issue_rows(picks, bookings, today):
    return [{"pnr": bookings[t]["pnr"], "ticket_number": t, "airline_code": bookings[t]["airline_code"],
             "fare_class": bookings[t]["fare_class"], "od_pair": bookings[t]["od_pair"], "issue_date": today.isoformat(),
             "fare_amount": bookings[t]["fare_amount"], "currency": bookings[t]["currency"], "agency_iata": AGENCY_IATA}
            for t in picks]


def check_rows(name, rows):
    """The processor's own classify(): every row must come out 'validated', or we don't upload."""
    file_rules, rules = validator.load_rules(PROCESSOR / "rules" / "validation_rules.json")[:2]
    ref, _ = validator.load_ref(PROCESSOR / "rules" / "ref")
    file_result, results = validator.classify(validator.business_date(name), COLUMNS, rows, file_rules, rules, ref)
    bad = [(r["line"], r["rule"]) for r in results if r["route"] != "validated"]
    if file_result["route"] != "accepted" or bad:
        sys.exit(f"ticket issue file would not validate: file={file_result} rows={bad}")


def write_csv(path, rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8", newline="")


# ---------- steps 2-4: Module 4, the wire, Module 5 ----------
def wait_for(what, fn, timeout, every=5):
    end = time.time() + timeout
    while time.time() < end:
        out = fn()
        if out is not None:
            return out
        time.sleep(every)
    sys.exit(f"timed out after {timeout} s waiting for {what}")


def module4(s3, b4, path, run, today):
    raw = f"raw/{path.name}"
    s3.upload_file(str(path), b4, raw, ExtraArgs={"Metadata": {"correlation-id": f"{run}-batch"}})
    mkey = f"manifests/business_date={today.isoformat()}/{path.name}.manifest.json"

    def manifest():
        try:
            return json.loads(s3.get_object(Bucket=b4, Key=mkey)["Body"].read())
        except s3.exceptions.NoSuchKey:
            return None
    m = wait_for(f"s3://{b4}/{mkey}", manifest, 300)
    if m.get("file_route") != "accepted" or m.get("validated") != TICKETS_PER_RUN or not m.get("balanced"):
        sys.exit(f"module 4 did not validate all {TICKETS_PER_RUN}: route={m.get('file_route')} "
                 f"validated={m.get('validated')} quarantined={m.get('quarantined')} balanced={m.get('balanced')}")
    return raw, mkey, m


def wire(s3, b4, b5, path, today):
    key = f"validated/business_date={today.isoformat()}/{path.name}"
    s3.copy_object(Bucket=b5, Key=key, CopySource={"Bucket": b4, "Key": key})
    return key


def module5(run):
    ecs = boto3.client("ecs")
    r = ecs.run_task(cluster=os.environ["CL5"], taskDefinition=os.environ["TD5"], launchType="FARGATE",
                     networkConfiguration={"awsvpcConfiguration": {"subnets": [os.environ["SUBNET5"]],
                                                                   "securityGroups": [os.environ["SG5"]],
                                                                   "assignPublicIp": "ENABLED"}},
                     overrides={"containerOverrides": [{"name": "enrich", "environment": [
                         {"name": "CORRELATION_ID", "value": f"{run}-job"}]}]})
    if r.get("failures") or not r.get("tasks"):
        sys.exit(f"run-task failed: {r.get('failures')}")
    arn = r["tasks"][0]["taskArn"]
    print(f"  4 module 5   task {arn.rsplit('/', 1)[-1]} started (correlation {run}-job), waiting for STOPPED", flush=True)

    def stopped():
        t = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[arn])["tasks"][0]
        return t if t["lastStatus"] == "STOPPED" else None
    t = wait_for("the enrich task to stop", stopped, 900, every=10)
    code = next((c.get("exitCode") for c in t["containers"] if c["name"] == "enrich"), None)
    if code != 0:
        sys.exit(f"enrich task stopped with exit code {code}: {t.get('stoppedReason')}")
    return arn.rsplit("/", 1)[-1]


# ---------- steps 5-6: warm, then the cancellations ----------
def warm():
    r = subprocess.run([sys.executable, str(ROOT / "day8" / "scripts" / "invoke_model.py"), "--warm"],
                       capture_output=True, text=True, env=os.environ)
    if r.returncode != 0:
        sys.exit(f"warming the model failed (exit {r.returncode}): {r.stderr.strip()[-300:]}")
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else "warm"


def post(event, run):
    req = urllib.request.Request(os.environ["API"], data=json.dumps(event).encode(), method="POST", headers={
        "Content-Type": "application/json", "x-api-key": os.environ["KEY"],
        "X-Correlation-Id": f"{run}-{event['pnr']}"})
    for _ in (1, 2):                                   # one retry on a network drop; an HTTP answer is final
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"network error ({type(getattr(e, 'reason', e)).__name__})"
    return last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d10-001 (the correlation prefix)")
    a = ap.parse_args()
    need()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    today = now.date()
    bookings = json.loads((DECIDER / "ref" / "bookings.json").read_text())["bookings"]
    ref = load_ref(DECIDER / "ref")
    s3 = boto3.client("s3")
    RUNS.mkdir(parents=True, exist_ok=True)
    path = RUNS / f"ticket_issue_{AIRLINE}_{today.isoformat()}_{a.run}.csv"
    refuse_used_run(s3, os.environ["B4"], a.run, f"raw/{path.name}")
    journal = Journal(a.run)

    # 1
    picks = pick(a.run, bookings, used_tickets(os.environ["TICKETS"]), ref, today, now)
    rows = issue_rows(picks, bookings, today)
    check_rows(path.name, rows)
    write_csv(path, rows)
    journal.step("ticket_issue", f"{a.run}-batch", "validated_locally", rows=len(rows))
    print(f"  1 ticket issue  {path.name}: {len(rows)} rows, all pass validation_rules.json")
    # 2
    raw, mkey, m = module4(s3, os.environ["B4"], path, a.run, today)
    journal.step("module4", f"{a.run}-batch", "manifest_balanced", validated=m["validated"],
                 quarantined=sum((m.get("quarantined") or {}).values()))
    print(f"  2 module 4   s3://{os.environ['B4']}/{raw} -> manifest validated={m['validated']} balanced={m['balanced']}",
          flush=True)
    # 3
    vkey = wire(s3, os.environ["B4"], os.environ["B5"], path, today)
    journal.step("wire_4_to_5", f"{a.run}-batch", "copied", objects=1)
    print(f"  3 wire 4->5  s3://{os.environ['B5']}/{vkey}", flush=True)
    # 4
    task = module5(a.run)
    journal.step("module5", f"{a.run}-job", "exit_0", task_id=task)
    print(f"  4 module 5   task {task} STOPPED, exit 0")
    # 5
    warmed = warm()
    journal.step("warm_model", f"{a.run}-warm", "warm")
    print(f"  5 warm       {warmed}", flush=True)
    # 6
    sent_at = datetime.now(timezone.utc).replace(microsecond=0)
    tickets, codes = [], {}
    for t in picks:
        ev = cancellation(a.run, t, bookings[t], sent_at)
        code = post(ev, a.run)
        codes[code] = codes.get(code, 0) + 1
        decision, rule = predict(ref, t, bookings[t], a.run, sent_at)
        tickets.append({"pnr": ev["pnr"], "ticket_number": t, "event_id": ev["event_id"],
                        "correlation_id": f"{a.run}-{ev['pnr']}", "http": code,
                        "predicted_decision": decision, "predicted_rule": rule})
        journal.step("cancellation", f"{a.run}-{ev['pnr']}", f"http_{code}", event_id=ev["event_id"])
    print(f"  6 modules 6-8  {len(picks)} cancellations via the API: "
          + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items(), key=lambda kv: str(kv[0]))))
    for x in tickets:
        print(f"      {x['pnr']}  {x['ticket_number']}  {x['event_id']:<26} predicted {x['predicted_decision']} "
              f"{x['predicted_rule']}  (before the model)")

    record = {"run": a.run, "business_date": today.isoformat(), "file": path.name, "raw_key": raw,
              "manifest_key": mkey, "validated_key": vkey, "task_id": task, "sent_at": sent_at.isoformat(),
              "tickets": tickets}
    (RUNS / f"{a.run}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    print(f"run {a.run}: -> day10/runs/{a.run}.json. Trace it in about 2 minutes:\n"
          f"  python3 day9/scripts/insights.py trace 30 --run {a.run}\n"
          f"  python3 day9/scripts/insights.py trace 30 --run {tickets[0]['correlation_id']}   (the high-value one)")
    return 0 if set(codes) == {200} else 1


if __name__ == "__main__":
    sys.exit(main())
