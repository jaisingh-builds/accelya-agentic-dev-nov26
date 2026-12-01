#!/usr/bin/env python3
"""Publish a run of synthetic cancellation STORIES, each with a known expected outcome (written to day7/runs/<run>.json).

Usage (from the repo root, after source day7/scripts/env.sh <id>):
    python3 day7/scripts/publish_events.py --run $L-d7-001             # Lab 3: every story below
    python3 day7/scripts/publish_events.py --run $L-d7-002 --poison    # Lab 4: plus one event whose booking doesn't exist

Through YOUR API (a normal producer; X-Correlation-Id = <run>-<pnr>):
  flex, saver           APPROVE R-FLEX / R-SAVER
  highvalue             MANUAL_REVIEW R-HIGHVALUE        (-> review inbox)
  unknown               MANUAL_REVIEW R-UNKNOWN          (-> review inbox)
  mismatch              MANUAL_REVIEW R-FAREMISMATCH     (event fare != booking; -> review inbox)
  noshow                REJECT R-NOSHOW
  twice                 the same ticket cancelled again later: 01 APPROVE, 02 REJECT R-DUPREFUND
  late                  03 arrives before 02 (producer clock skew): 03 APPROVE, 02 REJECT R-STALE
Straight to the queue (what the API can't stop):
  replay                the flex event again, new MessageDeduplicationId     -> refund.duplicate_skipped
  conflict              the saver event_id with a different fare              -> refund.conflict R-CONFLICT (-> inbox)
  bypass                a producer with queue access skips the API: fare as a number -> REJECT R-INVALID, quarantined
--poison: one more PNR whose ticket isn't in ref/bookings.json -> retried 5 times -> DLQ (Lab 4).

Tickets come from day7/src/decider/ref/bookings.json, seeded by the run id; tickets already in YOUR ticket-state
table are skipped, so a new run never collides with an earlier one.
"""
import argparse
import hashlib
import json
import os
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
BOOKINGS = json.loads((ROOT / "day7/src/decider/ref/bookings.json").read_text())["bookings"]
RUNS = ROOT / "day7" / "runs"
FAMILY = {**dict.fromkeys("YBM", "FLEX"), **dict.fromkeys("KLQV", "SAVER"), **dict.fromkeys("JCD", "BUSINESS"), "Z": None}


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def event(ticket, n, ts_min, **over):
    b = BOOKINGS[ticket]
    e = {"event_id": f"evt-{b['pnr']}-{n:02d}", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
         "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
         "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
         "fare_amount": b["fare_amount"], "currency": b["currency"], "cancellation_timestamp": f"2026-11-30T06:{ts_min:02d}:00Z",
         "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}
    e.update(over)
    return e


class Picker:
    def __init__(self, run, used):
        self.rnd = random.Random(run)
        self.taken = set(used)
        self.pnrs = set()

    def pick(self, pred):
        cands = sorted(t for t, b in BOOKINGS.items()
                       if t not in self.taken and b["pnr"] not in self.pnrs and pred(b))
        if not cands:
            sys.exit("no unused ticket left for a story: deploy a fresh stack, or ask the trainer")
        t = self.rnd.choice(cands)
        self.taken.add(t)
        self.pnrs.add(BOOKINGS[t]["pnr"])
        return t


def used_tickets(table):
    if not table:
        return set()
    ddb, out, kw = boto3.client("dynamodb"), set(), {}
    while True:
        page = ddb.scan(TableName=table, ProjectionExpression="ticket_number", **kw)
        out |= {i["ticket_number"]["S"] for i in page.get("Items", [])}
        if "LastEvaluatedKey" not in page:
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d7-001 (also the correlation prefix)")
    ap.add_argument("--poison", action="store_true", help="add one event whose booking doesn't exist (Lab 4)")
    a = ap.parse_args()
    api, key, q = os.environ.get("API"), os.environ.get("KEY"), os.environ.get("Q")
    if not (api and key and q):
        print("API, KEY and Q are not set: source day7/scripts/env.sh <your-id>"); return 2
    p = Picker(a.run, used_tickets(os.environ.get("TICKETS")))
    inr = lambda b: b["currency"] == "INR"                                          # noqa: E731
    t = {"flex": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] == "FLEX"),
         "saver": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] == "SAVER"),
         "highvalue": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] == "BUSINESS" and float(b["fare_amount"]) >= 50000),
         "unknown": p.pick(lambda b: b["fare_class"] == "Z"),
         "mismatch": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] == "FLEX"),
         "noshow": p.pick(lambda b: FAMILY[b["fare_class"]] == "SAVER"),
         "twice": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] == "SAVER"),
         "late": p.pick(lambda b: inr(b) and FAMILY[b["fare_class"]] in ("FLEX", "SAVER"))}
    rule = lambda tk: "R-" + FAMILY[BOOKINGS[tk]["fare_class"]]                     # noqa: E731
    mism = BOOKINGS[t["mismatch"]]
    stories = [  # (story, event, expected outcome)
        ("flex", event(t["flex"], 1, 1), "R-FLEX"),
        ("saver", event(t["saver"], 1, 2), "R-SAVER"),
        ("highvalue", event(t["highvalue"], 1, 3), "R-HIGHVALUE"),
        ("unknown", event(t["unknown"], 1, 4), "R-UNKNOWN"),
        ("mismatch", event(t["mismatch"], 1, 5, fare_amount=f"{float(mism['fare_amount']) + 100:.2f}"), "R-FAREMISMATCH"),
        ("noshow", event(t["noshow"], 1, 6, no_show_flag=True), "R-NOSHOW"),
        ("twice", event(t["twice"], 1, 7), "R-SAVER"),
        ("twice", event(t["twice"], 2, 8), "R-DUPREFUND"),
        ("late", event(t["late"], 3, 10), rule(t["late"])),
        ("late", event(t["late"], 2, 9), "R-STALE"),
    ]
    sent, codes = [], {}
    for story, ev, expect in stories:
        code = post(api, key, f"{a.run}-{ev['pnr']}", ev)
        codes[code] = codes.get(code, 0) + 1
        sent.append({"story": story, "event_id": ev["event_id"], "pnr": ev["pnr"], "via": "api", "http": code, "expect": expect})

    sqs = boto3.client("sqs")

    def direct(story, ev, dedup, cid, expect):
        sqs.send_message(QueueUrl=q, MessageBody=json.dumps(ev), MessageGroupId=ev["pnr"], MessageDeduplicationId=dedup,
                         MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": cid}})
        sent.append({"story": story, "event_id": ev["event_id"], "pnr": ev["pnr"], "via": "sqs", "http": None, "expect": expect})

    flex_ev, saver_ev = stories[0][1], stories[1][1]
    direct("replay", flex_ev, f"replay-{flex_ev['event_id']}", f"{a.run}-{flex_ev['pnr']}-replay", "duplicate")
    direct("conflict", dict(saver_ev, fare_amount="1.00"), f"conflict-{saver_ev['event_id']}",
           f"{a.run}-{saver_ev['pnr']}-conflict", "R-CONFLICT")
    bypass = p.pick(lambda b: True)
    bad = event(bypass, 1, 11)
    bad["fare_amount"] = float(bad["fare_amount"])                      # a JSON number: the API would have said 400
    direct("bypass", bad, f"bypass-{bad['event_id']}", f"{a.run}-{bad['pnr']}", "R-INVALID")
    poison = None
    if a.poison:
        pnr = "PZN" + a.run[-3:].upper().replace("-", "X")[:3].rjust(3, "X")
        poison = dict(event(t["flex"], 1, 12), pnr=pnr, event_id=f"evt-{pnr}-01",
                      ticket_number="098-99" + str(int(hashlib.sha256(a.run.encode()).hexdigest(), 16) % 10**8).rjust(8, "0"))
        code = post(api, key, f"{a.run}-{pnr}", poison)
        codes[code] = codes.get(code, 0) + 1
        sent.append({"story": "poison", "event_id": poison["event_id"], "pnr": pnr, "via": "api", "http": code, "expect": "dlq"})

    RUNS.mkdir(exist_ok=True)
    (RUNS / f"{a.run}.json").write_text(json.dumps({"run": a.run, "sent": sent}, indent=1) + "\n")
    for s in sent:
        print(f"  {s['via']:<3} {str(s['http'] or ''):<3} {s['event_id']:<16} {s['story']:<9} expect {s['expect']}")
    print(f"run {a.run}: {len(sent)} events ({sum(codes.values())} via the API: "
          + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items())) + f")  ->  day7/runs/{a.run}.json")
    if poison:
        print(f"poison: {poison['event_id']}  correlation_id {a.run}-{poison['pnr']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
