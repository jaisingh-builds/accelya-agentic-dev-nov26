#!/usr/bin/env python3
"""Mark every story of a run (day8/runs/<run>.json, written by publish_events.py) against the decider's logs.

    python3 day8/scripts/lambda_logs.py 15 | python3 day8/scripts/check_decisions.py $L-d8-001
Per story, two checks, from the log lines alone (no body, no amounts, no features):
  decision  refund.decided (decision, refund_rule_id), or refund.duplicate_skipped for the replay
  model     scored stories: one inference.scored (or inference.failed in a --fallback run) with the expected
            recommendation and the pinned model_version; every other story: NO inference line at all
✓ both as expected, ✗ something else, … nothing yet (wait and run again).
"""
import json
import os
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "runs"


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    run = sys.argv[1]
    manifest = json.loads((RUNS / f"{run}.json").read_text())
    pinned = os.environ.get("MV")
    by_event = {}
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if str(line.get("correlation_id", "")).startswith(run) and line.get("event_id"):
            by_event.setdefault(line["event_id"], []).append(line)

    ok = bad = waiting = 0
    for s in manifest["sent"]:
        lines = by_event.get(s["event_id"], [])
        mine = [x for x in lines if x["correlation_id"].endswith("-replay") == (s["story"] == "replay")]
        exp = s["expect"]
        if exp == "duplicate":
            got = "duplicate_skipped" if any(x["message"] == "refund.duplicate_skipped" for x in mine) else None
            good = got is not None
        else:
            dec = [x for x in mine if x["message"] == "refund.decided"]
            got = f"{dec[0]['decision']} {dec[0]['refund_rule_id']}" if dec else None
            good = bool(dec) and dec[0]["refund_rule_id"] == exp
        inf = [x for x in mine if x["message"] in ("inference.scored", "inference.failed")]
        if s["scored"]:
            want = "inference.failed" if s["recommendation"] == "no_model" else "inference.scored"
            hit = [x for x in inf if x["message"] == want and x.get("recommendation") == s["recommendation"]
                   and (not pinned or x.get("model_version") == pinned)]
            model = (f"{inf[-1]['message']} {inf[-1].get('recommendation')} {inf[-1].get('model_version')}"
                     + (f" {inf[-1].get('error_code')}" if inf[-1].get("error_code") else "")
                     + f" {inf[-1].get('inference_ms')} ms") if inf else "no inference line yet"
            model_ok = bool(hit)
        else:
            model = "model not called" if not inf else f"UNEXPECTED {inf[0]['message']}"
            model_ok = not inf
        if got is None:
            mark = "…"
        else:
            mark = "✓" if good and model_ok else "✗"
        ok, bad, waiting = ok + (mark == "✓"), bad + (mark == "✗"), waiting + (mark == "…")
        print(f"  {mark} {s['story']:<9} {s['event_id']:<16} expect {exp:<13} got {got or 'nothing yet':<26} {model}")
    n = len(manifest["sent"])
    verdict = "ALL AS EXPECTED" if ok == n else ("WAIT and run again" if not bad else "CHECK THE ✗ LINES")
    print(f"run {run}: {ok}/{n} as expected, {bad} different, {waiting} pending  ->  {verdict}")
    return 0 if ok == n else 1


if __name__ == "__main__":
    sys.exit(main())
