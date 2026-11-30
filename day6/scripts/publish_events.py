#!/usr/bin/env python3
"""Publish synthetic cancellation events to YOUR API (hop 1), the way a producer would.

Usage (from the repo root, after source day6/scripts/env.sh <id>):
    python3 day6/scripts/publish_events.py --run $L-d6-001                      # 6 PNRs, 1-3 tickets each, all v1.0
    python3 day6/scripts/publish_events.py --run $L-d6-002 --v11 1              # 2nd event of 1 PNR is schema 1.1
    python3 day6/scripts/publish_events.py --run $L-d6-003 --invalid 1          # plus 1 invalid event (API answers 400)
Each run makes its own PNRs and event_ids (evt-<pnr>-<n>), so runs don't collide in the 5-minute dedup window.
Events are sent round-robin across PNRs (1st of every PNR, then 2nd, ...), so per-PNR order is worth checking.
X-Correlation-Id = <run>-<pnr>: one id per PNR's cancellation journey. API key from $KEY, URL from $API.
"""
import argparse
import json
import os
import random
import sys
import urllib.error
import urllib.request

A, D = "ABCDEFGHJKLMNPQRSTUVWXYZ", "23456789"
ROUTES = {"AI": ("098", ["BOM-DEL", "DEL-BOM", "BLR-SIN", "MAA-DXB", "DEL-LHR"]),
          "BA": ("125", ["BOM-LHR", "DEL-LHR"]), "EK": ("176", ["BOM-DXB", "DEL-DXB", "DXB-JFK"])}


def journeys(run, pnrs):
    rnd = random.Random(run)
    out = []
    for _ in range(pnrs):
        pnr = "".join(rnd.choice(A + D) for _ in range(6))
        al = rnd.choice(sorted(ROUTES))
        prefix, routes = ROUTES[al]
        od, cls = rnd.choice(routes), rnd.choice("YBMKLQJ")
        events = []
        for n in range(1, rnd.randint(1, 3) + 1):
            events.append({"event_id": f"evt-{pnr}-{n:02d}", "event_type": "cancellation", "schema_version": "1.0",
                           "pnr": pnr, "ticket_number": f"{prefix}-{rnd.randint(10**9, 10**10 - 1)}", "airline_code": al,
                           "fare_class": cls, "od_pair": od, "journey_date": "2026-12-12", "departure_status": "scheduled",
                           "no_show_flag": False, "fare_amount": f"{rnd.randint(3500, 95000)}.{rnd.randint(0, 99):02d}",
                           "currency": "INR", "cancellation_timestamp": f"2026-11-30T05:{10 + n:02d}:00Z",
                           "passenger_name": "Synthetic Passenger", "contact_email": "passenger@example.com"})
        out.append((pnr, events))
    return out


def post(api, key, cid, event):
    req = urllib.request.Request(api, data=json.dumps(event).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="run id, e.g. <id>-d6-001 (also the correlation prefix)")
    ap.add_argument("--pnrs", type=int, default=6)
    ap.add_argument("--v11", type=int, default=0, help="how many PNRs get a schema 1.1 2nd event (adds 'channel')")
    ap.add_argument("--invalid", type=int, default=0, help="extra invalid events (fare as a JSON number)")
    a = ap.parse_args()
    api, key = os.environ.get("API"), os.environ.get("KEY")
    if not (api and key):
        print("API and KEY are not set: source day6/scripts/env.sh <your-id>"); return 2
    js = journeys(a.run, a.pnrs)
    v11 = [p for p, ev in sorted(js, key=lambda j: -len(j[1])) if len(ev) >= 2][: a.v11]   # 3-event PNRs first
    for p, ev in js:
        if p in v11:
            if len(ev) == 2:                        # make sure a later event of this PNR exists (Lab 4 is about it)
                ev.append(dict(ev[1], event_id=f"evt-{p}-03", ticket_number=ev[1]["ticket_number"][:-1] + "7",
                               cancellation_timestamp="2026-11-30T05:13:00Z"))
            ev[1].update(schema_version="1.1", channel="agency")
    sent, codes = [], {}
    for n in range(max(len(ev) for _, ev in js)):
        for p, ev in js:
            if n < len(ev):
                code = post(api, key, f"{a.run}-{p}", ev[n])
                codes[code] = codes.get(code, 0) + 1
                sent.append((p, ev[n]["event_id"], ev[n]["schema_version"], code))
    for i in range(a.invalid):
        bad = dict(js[0][1][0], event_id=f"evt-{js[0][0]}-9{i}", fare_amount=8450.0)
        code = post(api, key, f"{a.run}-invalid", bad)
        codes[code] = codes.get(code, 0) + 1
        sent.append((js[0][0], bad["event_id"], "1.0 (fare as number)", code))
    for p, eid, ver, code in sent:
        print(f"  {code}  {eid:<16} schema {ver}")
    print(f"run {a.run}: {len(js)} PNRs, {len(sent)} events sent  ->  " + ", ".join(f"HTTP {k}: {v}" for k, v in sorted(codes.items())))
    if v11:
        print(f"schema 1.1 event on PNR(s): {', '.join(v11)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
