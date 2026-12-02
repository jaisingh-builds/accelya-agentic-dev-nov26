#!/usr/bin/env python3
"""Publish a run of synthetic cancellation STORIES, each with a known expected outcome (written to day8/runs/<run>.json).

Usage (from the repo root, after source day8/scripts/env.sh <id>):
    python3 day8/scripts/publish_events.py --run $L-d8-001               # Lab 4: the model in the decision
    python3 day8/scripts/publish_events.py --run $L-d8-002 --fallback    # Lab 5: the model is unavailable

Through YOUR API (X-Correlation-Id = <run>-<pnr>):
  low        FLEX, cancelled 10 days out, small refund    APPROVE R-FLEX           scored: auto_approve
  saver      SAVER, cancelled 10 days out                 APPROVE R-SAVER          scored: auto_approve
  watch      BUSINESS, large refund, ~a day before        MANUAL_REVIEW R-RISK     scored: manual_review
  hold       BUSINESS, large refund, hours before         MANUAL_REVIEW R-RISKHIGH scored: reject_suggested
  highvalue  BUSINESS, refund >= the threshold            MANUAL_REVIEW R-HIGHVALUE  NOT scored (already a review)
  noshow     no-show                                      REJECT R-NOSHOW            NOT scored (rules decide)
Straight to the queue:
  replay     the 'low' event again                        refund.duplicate_skipped   NOT scored again (stored decision)
--fallback: low, saver, watch, highvalue, noshow. Every story the model would have scored becomes MANUAL_REVIEW
R-NOMODEL; highvalue and noshow don't change, because they never needed the model.

The expected class is computed here from day8/model/model.json and ref/policy.json (the same formula as the model card),
and the cancellation time is chosen so each story sits well inside its band. Tickets already in YOUR ticket-state
table are skipped, so a new run never collides with an earlier one.
"""
import argparse
import json
import math
import os
import random
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
REF = ROOT / "day8/src/decider/ref"
BOOKINGS = json.loads((REF / "bookings.json").read_text())["bookings"]
POLICY = json.loads((REF / "policy.json").read_text())
MODEL = json.loads((ROOT / "day8/model/model.json").read_text())
RUNS = ROOT / "day8" / "runs"
FAMILY = {**dict.fromkeys("YBM", "FLEX"), **dict.fromkeys("KLQV", "SAVER"), **dict.fromkeys("JCD", "BUSINESS"), "Z": None}
PCT = {"FLEX": 100, "BUSINESS": 100, "SAVER": 75}
BANDS = POLICY["risk_bands"]
CLASS_RULE = {"auto_approve": None, "manual_review": "R-RISK", "reject_suggested": "R-RISKHIGH"}


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def cancelled_at(ticket, hours):
    departs = datetime.strptime(BOOKINGS[ticket]["journey_date"], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return (departs - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


def event(ticket, n, hours, **over):
    b = BOOKINGS[ticket]
    e = {"event_id": f"evt-{b['pnr']}-{n:02d}", "event_type": "cancellation", "schema_version": "1.0", "pnr": b["pnr"],
         "ticket_number": ticket, "airline_code": b["airline_code"], "fare_class": b["fare_class"], "od_pair": b["od_pair"],
         "journey_date": b["journey_date"], "departure_status": "scheduled", "no_show_flag": False,
         "fare_amount": b["fare_amount"], "currency": b["currency"], "cancellation_timestamp": cancelled_at(ticket, hours),
         "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"}
    e.update(over)
    return e


def score(ticket, hours):
    """The model card's formula (day8/model/MODEL_CARD.md), for choosing stories only. The decider asks the endpoint."""
    b = BOOKINGS[ticket]
    fam = FAMILY[b["fare_class"]]
    refund = float(b["fare_amount"]) * PCT[fam] / 100
    x = {"amount_ratio": round(refund / float(POLICY["high_value_threshold"][b["currency"]]), 4),
         "log_hours": round(math.log1p(hours), 4),
         "family_business": int(fam == "BUSINESS"), "family_saver": int(fam == "SAVER")}
    z = MODEL["intercept"] + sum(c * x[f] for c, f in zip(MODEL["coef"], MODEL["features"]))
    return 1 / (1 + math.exp(-z))


def band(s):
    return ("auto_approve" if s < float(BANDS["manual_review"]) else
            "manual_review" if s < float(BANDS["reject_suggested"]) else "reject_suggested")


def hours_for(ticket, target):
    """The cancellation lead time (whole hours, 1-240) that puts this ticket's score nearest the target."""
    return min(range(1, 241), key=lambda h: abs(score(ticket, h) - target))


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
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d8-001 (also the correlation prefix)")
    ap.add_argument("--fallback", action="store_true", help="Lab 5: expect R-NOMODEL wherever the model would score")
    a = ap.parse_args()
    api, key, q = os.environ.get("API"), os.environ.get("KEY"), os.environ.get("Q")
    if not (api and key and q):
        print("API, KEY and Q are not set: source day8/scripts/env.sh <your-id>"); return 2
    p = Picker(a.run, used_tickets(os.environ.get("TICKETS")))
    inr = lambda b: b["currency"] == "INR"                                          # noqa: E731
    fam = lambda b, f: FAMILY[b["fare_class"]] == f                                 # noqa: E731
    large = lambda b: inr(b) and fam(b, "BUSINESS") and 36000 <= float(b["fare_amount"]) <= 49500   # noqa: E731
    t = {"low": p.pick(lambda b: inr(b) and fam(b, "FLEX") and float(b["fare_amount"]) <= 12000),
         "saver": p.pick(lambda b: inr(b) and fam(b, "SAVER")),
         "watch": p.pick(large), "hold": p.pick(large),
         "highvalue": p.pick(lambda b: inr(b) and fam(b, "BUSINESS") and float(b["fare_amount"]) >= 55000),
         "noshow": p.pick(lambda b: inr(b) and fam(b, "SAVER"))}
    hours = {"low": 240, "saver": 240, "watch": hours_for(t["watch"], 0.52), "hold": hours_for(t["hold"], 0.85),
             "highvalue": 48, "noshow": 240}
    rule = lambda tk: "R-" + FAMILY[BOOKINGS[tk]["fare_class"]]                     # noqa: E731

    def scored(story):
        s = score(t[story], hours[story])
        cls = band(s)
        exp = "R-NOMODEL" if a.fallback else (CLASS_RULE[cls] or rule(t[story]))
        return exp, ("no_model" if a.fallback else cls), round(s, 3)

    names = ["low", "saver", "watch"] + ([] if a.fallback else ["hold"]) + ["highvalue", "noshow"]
    stories = []
    for n in names:
        ev = event(t[n], 1, hours[n], **({"no_show_flag": True} if n == "noshow" else {}))
        if n in ("highvalue", "noshow"):
            stories.append((n, ev, "R-HIGHVALUE" if n == "highvalue" else "R-NOSHOW", None, None))
        else:
            exp, cls, s = scored(n)
            stories.append((n, ev, exp, cls, s))

    sent, codes = [], {}
    for story, ev, expect, cls, s in stories:
        code = post(api, key, f"{a.run}-{ev['pnr']}", ev)
        codes[code] = codes.get(code, 0) + 1
        sent.append({"story": story, "event_id": ev["event_id"], "pnr": ev["pnr"], "via": "api", "http": code,
                     "expect": expect, "scored": cls is not None, "recommendation": cls, "model_score": s,
                     "hours_before": hours[story]})
    if not a.fallback:
        low = stories[0][1]
        boto3.client("sqs").send_message(
            QueueUrl=q, MessageBody=json.dumps(low), MessageGroupId=low["pnr"],
            MessageDeduplicationId=f"replay-{low['event_id']}",
            MessageAttributes={"correlation_id": {"DataType": "String", "StringValue": f"{a.run}-{low['pnr']}-replay"}})
        sent.append({"story": "replay", "event_id": low["event_id"], "pnr": low["pnr"], "via": "sqs", "http": None,
                     "expect": "duplicate", "scored": False, "recommendation": None, "model_score": None,
                     "hours_before": hours["low"]})

    RUNS.mkdir(exist_ok=True)
    (RUNS / f"{a.run}.json").write_text(json.dumps({"run": a.run, "fallback": a.fallback, "sent": sent}, indent=1) + "\n")
    for s in sent:
        model = f"model {s['recommendation']}" if s["scored"] else "model not called"
        print(f"  {s['via']:<3} {str(s['http'] or ''):<3} {s['event_id']:<16} {s['story']:<9} "
              f"{s['hours_before']:>3}h before  expect {s['expect']:<13} {model}")
    print(f"run {a.run}: {len(sent)} events ({sum(codes.values())} via the API: "
          + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items())) + f")  ->  day8/runs/{a.run}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
