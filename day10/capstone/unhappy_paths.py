#!/usr/bin/env python3
"""Unhappy-path evidence for the capstone (backlog #13, peer review akhil F3): send, then prove from state and logs.

    python3 day10/capstone/unhappy_paths.py stale  --run <id>-d10-uh1    # needs: source day9/scripts/env.sh <id>
    python3 day10/capstone/unhappy_paths.py poison --run <id>-d10-uh1
    python3 day10/capstone/unhappy_paths.py check  --run <id>-d10-uh1    # after ~16 min: poison trail + DLQ + stale state

  stale   one unused AI ticket: cancellation A (now), then cancellation B for the SAME ticket with an EARLIER
          cancellation_timestamp. Expected: A decided, B = REJECT R-STALE, and the ticket-state item is byte-identical
          before and after B (a stale event never moves the ticket)
  poison  a well-formed cancellation for a ticket that is NOT in the booking reference. Expected: BookingNotFound on
          every attempt, event.retrying x4, event.dead_lettering on attempt 5, then the message in the events DLQ
  check   reads the decider log for both stories, the DLQ depth and the ticket item, and prints PASS / FAIL per claim
Identifiers and counts only on screen. The run record goes to day10/runs/<run>-unhappy.json (git-ignored).
"""
import argparse
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "day10" / "runs"
BOOKINGS = json.loads((ROOT / "day8/src/decider/ref/bookings.json").read_text())["bookings"]
FAMILY = {"Y": "FLEX", "B": "FLEX", "M": "FLEX"}
POISON_TICKET = "098-9900000001"                     # valid format, not in bookings.json


def need(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        sys.exit(f"not set: {', '.join(missing)}. Run: source day9/scripts/env.sh <your-id>")
    return [os.environ[n] for n in names]


def ts(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def event(run, tag, ticket, b, cancelled_at):
    return {"event_id": f"evt-{b['pnr']}-{tag}-{hashlib.sha256(run.encode()).hexdigest()[:6]}",
            "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"], "ticket_number": ticket,
            "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
            "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
            "fare_amount": b["fare_amount"], "currency": b["currency"], "cancellation_timestamp": ts(cancelled_at)}


def post(api, key, cid, ev):
    req = urllib.request.Request(api, data=json.dumps(ev).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def ticket_item(ddb, table, ticket):
    return ddb.get_item(TableName=table, Key={"ticket_number": {"S": ticket}}, ConsistentRead=True).get("Item")


def decider_lines(logs, group, cid_prefix, since_ms):
    out = []
    for page in logs.get_paginator("filter_log_events").paginate(logGroupName=group, startTime=since_ms,
                                                                 filterPattern=f'"{cid_prefix}"'):
        for e in page["events"]:
            m = e["message"]
            try:
                d = json.loads(m[m.index("{"):])
            except ValueError:
                continue
            if str(d.get("correlation_id", "")).startswith(cid_prefix):
                out.append(d)
    return sorted(out, key=lambda d: d.get("ts", ""))


def record_path(run):
    return RUNS / f"{run}-unhappy.json"


def load_record(run):
    p = record_path(run)
    return json.loads(p.read_text()) if p.exists() else {"run": run}


def save_record(rec):
    RUNS.mkdir(parents=True, exist_ok=True)
    record_path(rec["run"]).write_text(json.dumps(rec, indent=1) + "\n")


def wait_for(fn, seconds, step=10):
    end = time.time() + seconds
    while time.time() < end:
        got = fn()
        if got:
            return got
        time.sleep(step)
    return None


def stale(a, boto3):
    api, key, table, learner = need("API", "KEY", "TICKETS", "L")
    ddb, logs = boto3.client("dynamodb"), boto3.client("logs")
    group = f"/aws/lambda/accelya-m8-{learner}-refund-decider"
    used = set()
    for page in ddb.get_paginator("scan").paginate(TableName=table, ProjectionExpression="ticket_number"):
        used |= {i["ticket_number"]["S"] for i in page["Items"]}
    soon = date.today() + timedelta(days=5)
    cands = sorted(t for t, b in BOOKINGS.items() if t not in used and b["airline_code"] == "AI" and b["currency"] == "INR"
                   and b["fare_class"] in FAMILY and date.fromisoformat(b["journey_date"]) >= soon
                   and float(b["fare_amount"]) < 20000)
    if not cands:
        sys.exit("no unused FLEX ticket left")
    ticket = cands[0]
    b = BOOKINGS[ticket]
    now = datetime.now(timezone.utc).replace(microsecond=0)
    cid = f"{a.run}-stale-{b['pnr']}"
    since = int(time.time() * 1000) - 5000
    ev_a, ev_b = event(a.run, "A", ticket, b, now), event(a.run, "B", ticket, b, now - timedelta(hours=1))
    print(f"  stale   ticket {ticket} pnr {b['pnr']}: A at {ev_a['cancellation_timestamp']}, "
          f"B at {ev_b['cancellation_timestamp']} (earlier)")
    print(f"  stale   POST A {ev_a['event_id']}: HTTP {post(api, key, cid, ev_a)}")
    decided_a = wait_for(lambda: [d for d in decider_lines(logs, group, cid, since)
                                  if d.get("message") == "refund.decided" and d.get("event_id") == ev_a["event_id"]], 180)
    if not decided_a:
        sys.exit("A was not decided within 180 s")
    before = ticket_item(ddb, table, ticket)
    print(f"  stale   A decided {decided_a[0]['decision']} {decided_a[0]['refund_rule_id']}; ticket state "
          f"{before.get('state', {}).get('S')} version {before.get('version', {}).get('N')}")
    print(f"  stale   POST B {ev_b['event_id']}: HTTP {post(api, key, cid, ev_b)}")
    decided_b = wait_for(lambda: [d for d in decider_lines(logs, group, cid, since)
                                  if d.get("message") == "refund.decided" and d.get("event_id") == ev_b["event_id"]], 180)
    after = ticket_item(ddb, table, ticket)
    rec = load_record(a.run)
    rec["stale"] = {"ticket": ticket, "pnr": b["pnr"], "correlation_id": cid, "event_a": ev_a["event_id"],
                    "event_b": ev_b["event_id"], "a": [decided_a[0]["decision"], decided_a[0]["refund_rule_id"]],
                    "b": [decided_b[0]["decision"], decided_b[0]["refund_rule_id"]] if decided_b else None,
                    "ticket_before_sha256": hashlib.sha256(json.dumps(before, sort_keys=True).encode()).hexdigest(),
                    "ticket_after_sha256": hashlib.sha256(json.dumps(after, sort_keys=True).encode()).hexdigest()}
    save_record(rec)
    s = rec["stale"]
    print(f"  stale   B decided {s['b']}; ticket item sha256 before {s['ticket_before_sha256'][:12]} "
          f"after {s['ticket_after_sha256'][:12]}")
    ok = s["b"] == ["REJECT", "R-STALE"] and s["ticket_before_sha256"] == s["ticket_after_sha256"]
    print(f"stale: {'PASS' if ok else 'FAIL'}  (B is REJECT R-STALE and the ticket item didn't change)")
    return 0 if ok else 1


def poison(a, boto3):
    api, key = need("API", "KEY")
    b = {"airline_code": "AI", "currency": "INR", "fare_amount": "5000.00", "fare_class": "Y",
         "journey_date": (date.today() + timedelta(days=10)).isoformat(), "od_pair": "DEL-BOM", "pnr": "PZNDRS"}
    ev = event(a.run, "P", POISON_TICKET, b, datetime.now(timezone.utc).replace(microsecond=0))
    cid = f"{a.run}-poison-{b['pnr']}"
    code = post(api, key, cid, ev)
    rec = load_record(a.run)
    rec["poison"] = {"ticket": POISON_TICKET, "event_id": ev["event_id"], "correlation_id": cid,
                     "sent_at": int(time.time() * 1000), "http": code}
    save_record(rec)
    print(f"  poison  POST {ev['event_id']} for ticket {POISON_TICKET} (not in the booking reference): HTTP {code}")
    print("poison: sent. Expect 5 attempts x 180 s visibility = ~15 min to the DLQ; then run 'check'")
    return 0 if code == 200 else 1


def check(a, boto3):
    learner, dlq, table = need("L", "DLQ", "TICKETS")
    rec = load_record(a.run)
    logs, sqs, ddb = boto3.client("logs"), boto3.client("sqs"), boto3.client("dynamodb")
    group = f"/aws/lambda/accelya-m8-{learner}-refund-decider"
    results = []
    if "stale" in rec:
        s = rec["stale"]
        now_item = ticket_item(ddb, table, s["ticket"])
        same = hashlib.sha256(json.dumps(now_item, sort_keys=True).encode()).hexdigest() == s["ticket_before_sha256"]
        results += [(f"stale: A decided, not stale ({' '.join(s['a'])})", s["a"][1] != "R-STALE"),
                    ("stale: B (earlier timestamp) = REJECT R-STALE", s["b"] == ["REJECT", "R-STALE"]),
                    ("stale: ticket item unchanged by B (and still unchanged now)", same and
                     s["ticket_before_sha256"] == s["ticket_after_sha256"])]
    if "poison" in rec:
        p = rec["poison"]
        lines = decider_lines(logs, group, p["correlation_id"], p["sent_at"] - 5000)
        fails = [d for d in lines if d.get("message") in ("event.retrying", "event.dead_lettering")]
        for d in fails:
            print(f"  poison  {d.get('ts')}  {d.get('message'):<21} attempt {d.get('attempt')}  "
                  f"{d.get('error_type')} / {d.get('error_code')}  code_version {d.get('code_version')}")
        attempts = [int(d.get("attempt", 0)) for d in fails]
        depth = int(sqs.get_queue_attributes(QueueUrl=dlq, AttributeNames=["ApproximateNumberOfMessages"])
                    ["Attributes"]["ApproximateNumberOfMessages"])
        print(f"  poison  events DLQ: {depth} visible")
        results += [("poison: every attempt is BookingNotFound", bool(fails) and
                     all(d.get("error_type") == "BookingNotFound" for d in fails)),
                    ("poison: attempts 1-4 event.retrying, attempt 5 event.dead_lettering",
                     attempts == [1, 2, 3, 4, 5] and fails[-1].get("message") == "event.dead_lettering"),
                    ("poison: the message reached the events DLQ", depth >= 1)]
    for name, ok in results:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    failed = [n for n, ok in results if not ok]
    print(f"unhappy paths: {len(results) - len(failed)}/{len(results)} PASS")
    return 0 if results and not failed else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("story", choices=["stale", "poison", "check"])
    ap.add_argument("--run", required=True)
    a = ap.parse_args()
    import boto3
    return {"stale": stale, "poison": poison, "check": check}[a.story](a, boto3)


if __name__ == "__main__":
    sys.exit(main())
