#!/usr/bin/env python3
"""Per-PNR order check: read raw log lines on stdin, keep event.accepted for one run, check each PNR's events
arrived in sequence (evt-<pnr>-01, -02, ...).

Usage:  python3 day6/scripts/lambda_logs.py 15 | python3 day6/scripts/check_order.py $L-d6-001
"""
import json
import sys
from collections import defaultdict


def main():
    run = sys.argv[1] if len(sys.argv) > 1 else ""
    seen = defaultdict(list)
    for line in sys.stdin:
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if x.get("message") == "event.accepted" and x.get("correlation_id", "").startswith(run):
            seen[x["pnr"]].append(int(x["event_id"].rsplit("-", 1)[1]))
    if not seen:
        print(f"no event.accepted lines for run '{run}' yet"); return 1
    ok = True
    for pnr in sorted(seen):
        seq = seen[pnr]
        good = seq == sorted(seq) and len(seq) == len(set(seq))
        ok &= good
        print(f"  {'✓' if good else '✗'} {pnr}: {' -> '.join(f'{n:02d}' for n in seq)}")
    total = sum(len(v) for v in seen.values())
    print(f"run {run}: {total} accepted across {len(seen)} PNRs, per-PNR order {'OK' if ok else 'BROKEN'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
