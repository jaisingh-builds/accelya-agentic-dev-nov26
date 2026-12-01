#!/usr/bin/env python3
"""Mark every story of a run (day7/runs/<run>.json, written by publish_events.py) against the decider's logs.

    python3 day7/scripts/lambda_logs.py 15 | python3 day7/scripts/check_decisions.py $L-d7-001
Per story: ✓ the expected outcome was logged, ✗ something else was, … nothing yet (wait and run again).
Outcomes come from the log lines alone: refund.decided (decision, refund_rule_id), refund.duplicate_skipped,
refund.conflict, event.retrying / event.dead_lettering. No body, no amounts.
"""
import json
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parents[1] / "runs"


def main():
    if len(sys.argv) != 2:
        print(__doc__); return 2
    run = sys.argv[1]
    manifest = json.loads((RUNS / f"{run}.json").read_text())
    by_event = {}
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if not str(line.get("correlation_id", "")).startswith(run):
            continue
        if line.get("event_id"):
            by_event.setdefault(line["event_id"], []).append(line)

    ok = bad = waiting = 0
    for s in manifest["sent"]:
        lines = by_event.get(s["event_id"], [])
        exp = s["expect"]
        if exp == "duplicate":
            hit = [x for x in lines if x["message"] == "refund.duplicate_skipped"]
            got = "duplicate_skipped" if hit else None
            good = bool(hit)
        elif exp == "R-CONFLICT":
            hit = [x for x in lines if x["message"] == "refund.conflict"]
            got = "refund.conflict R-CONFLICT" if hit else None
            good = bool(hit)
        elif exp == "dlq":
            att = [x.get("attempt") for x in lines if x["message"] in ("event.retrying", "event.dead_lettering")]
            dl = [x for x in lines if x["message"] == "event.dead_lettering"]
            got = (f"dead_lettering after attempts {sorted(att)}" if dl else f"retrying, attempts {sorted(att)}") if att else None
            good = bool(dl)
        else:
            dec = [x for x in lines if x["message"] == "refund.decided" and x.get("refund_rule_id") == exp]
            other = [x for x in lines if x["message"] == "refund.decided" and x.get("refund_rule_id") != exp]
            if s["story"] in ("flex", "saver") and not dec:        # the replay/conflict share these event_ids
                other = []
            got = f"{dec[0]['decision']} {exp}" if dec else (
                f"{other[0]['decision']} {other[0]['refund_rule_id']}" if other else None)
            good = bool(dec)
        mark = "✓" if good else ("…" if got is None or (exp == "dlq" and got) else "✗")
        ok, bad, waiting = ok + (mark == "✓"), bad + (mark == "✗"), waiting + (mark == "…")
        print(f"  {mark} {s['story']:<9} {s['event_id']:<16} expect {exp:<15} got {got or 'nothing yet'}")
    verdict = "ALL AS EXPECTED" if ok == len(manifest["sent"]) else ("WAIT and run again" if not bad else "CHECK THE ✗ LINES")
    print(f"run {run}: {ok}/{len(manifest['sent'])} as expected, {bad} different, {waiting} pending  ->  {verdict}")
    return 0 if ok == len(manifest["sent"]) else 1


if __name__ == "__main__":
    sys.exit(main())
