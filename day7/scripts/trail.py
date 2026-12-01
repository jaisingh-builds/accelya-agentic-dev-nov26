#!/usr/bin/env python3
"""Run YOUR Logs Insights query (day7/queries/dead_letter_trail.query) for one correlation_id across the decider's
log group ($LG) and the DLQ observations log group ($OBS), print the trail, and check it against the dead-letter trail
standard (course outline, Module 7). Logs only: never the queue, never the body.

    python3 day7/scripts/trail.py <correlation_id> [minutes, default 60]

In the query file, {correlation_id} is replaced by the id you pass. The standard, for a message that reached the DLQ:
  1 correlation_id and message ID              on every line
  2 the receive count at each attempt          attempts 1..maxReceiveCount, none missing
  3 the failure classification at each attempt error_code on every attempt
  4 the exception type and the boundary        error_type and boundary on every attempt
  5 the queue and consumer version             boundary names the queue; service and code_version on every attempt
  6 first receipt and dead-lettering times     the attempt-1 line; the final attempt's event.dead_lettering line
                                               (attempt 5 FAILED); and a dlq.observed line for the SAME message_id at
                                               or after it (the message was FIRST OBSERVED IN THE DLQ: dlq_watch.py)
  7 from logs alone                            no payload field in the result (fare_amount, passenger_name, ...)
"""
import os
import sys
import time
from pathlib import Path

import boto3

QUERY = Path(__file__).resolve().parents[1] / "queries" / "dead_letter_trail.query"
PAYLOAD = {"fare_amount", "refund_amount", "passenger_name", "contact_email", "body"}
SHOW = ["ts", "message", "attempt", "message_id", "error_type", "error_code", "code_version"]
ATTEMPT_MSGS = ("event.retrying", "event.dead_lettering")
RETRIES, WAIT_S = 4, 20


def run_query(groups, text, minutes):
    logs = boto3.client("logs")
    now = int(time.time())
    qid = logs.start_query(logGroupNames=groups, startTime=now - int(minutes * 60), endTime=now + 60,
                           queryString=text)["queryId"]
    for _ in range(60):
        time.sleep(1)
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
    if r["status"] != "Complete":
        sys.exit(f"query {r['status']}")
    return [{f["field"]: f["value"] for f in row if not f["field"].startswith("@ptr")} for row in r["results"]]


def check(rows, cid, max_rc):
    att = [r for r in rows if r.get("message") in ATTEMPT_MSGS]
    nums = sorted(int(r["attempt"]) for r in att if str(r.get("attempt", "")).isdigit())
    every = lambda *keys: bool(att) and all(r.get(k) for r in att for k in keys)            # noqa: E731
    first = [r for r in att if r.get("attempt") == "1"]
    dl = [r for r in att if r.get("message") == "event.dead_lettering"]
    obs = [r for r in rows if r.get("message") == "dlq.observed"]
    moved = bool(dl) and any(o.get("message_id") == dl[0].get("message_id") and o.get("ts", "") >= dl[0].get("ts", "~")
                             for o in obs)
    return [
        ("correlation_id and message ID", every("correlation_id", "message_id") and all(r["correlation_id"] == cid for r in att)),
        (f"receive count at each attempt (1..{max_rc})", nums == list(range(1, max_rc + 1))),
        ("failure classification at each attempt", every("error_code")),
        ("exception type and boundary", every("error_type", "boundary")),
        ("queue and consumer version", every("service", "code_version") and all("sqs(" in r["boundary"] for r in att)),
        ("first receipt, final failed attempt, first observed in DLQ", bool(first) and bool(first[0].get("ts")) and moved),
        ("from logs alone: no payload fields", not any(k in PAYLOAD for r in rows for k in r)),
    ]


def main():
    if len(sys.argv) < 2:
        print(__doc__); return 2
    cid, minutes = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 60
    groups = [g for g in (os.environ.get("LG"), os.environ.get("OBS")) if g]
    if len(groups) != 2:
        print("LG and OBS are not set: source day7/scripts/env.sh <your-id>"); return 2
    text = "\n".join(l for l in QUERY.read_text().splitlines() if not l.lstrip().startswith("#")).replace("{correlation_id}", cid)
    max_rc = int(os.environ.get("MAX_RECEIVE_COUNT", "5"))
    # Logs Insights indexes new lines with a delay: a query a minute or two after a line is written can miss it
    # (rehearsal jr19: attempt 3 of 5 missing at +2 min, present at +5 min). Re-run while the trail is incomplete.
    for attempt in range(1, RETRIES + 2):
        rows = run_query(groups, text, minutes)
        results = dict(check(rows, cid, max_rc))
        found = [r for r in rows if r.get("message") in ATTEMPT_MSGS]
        complete = results[f"receive count at each attempt (1..{max_rc})"] and \
            results["first receipt, final failed attempt, first observed in DLQ"]
        if complete or not found or attempt > RETRIES:
            break                    # complete, or the query finds no attempt rows at all (fix the query), or out of tries
        print(f"{len(rows)} row(s), trail incomplete: Logs Insights may still be indexing. Re-running in {WAIT_S} s ({attempt}/{RETRIES})")
        time.sleep(WAIT_S)
    print(f"{len(rows)} row(s) for correlation_id {cid}")
    for r in rows:
        print("  " + "  ".join(f"{k}={r[k]}" for k in SHOW if k in r))
    results = check(rows, cid, max_rc)
    print("\nDead-letter trail standard:")
    for name, ok in results:
        print(f"  {'✓' if ok else '✗'} {name}")
    passed = sum(ok for _, ok in results)
    print(f"\ntrail: {passed}/{len(results)}  ->  {'MEETS THE STANDARD' if passed == len(results) else 'fix the query (or the logs)'}")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
