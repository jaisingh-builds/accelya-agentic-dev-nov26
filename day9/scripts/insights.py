#!/usr/bin/env python3
"""Run a saved Logs Insights query (day9/queries/<name>.query) across YOUR estate's three log groups at once:
the batch processor (m4), the enrich job (m5) and the refund decider (m8).

    python3 day9/scripts/insights.py errors 30              # last 30 minutes (default 20)
    python3 day9/scripts/insights.py by_message 30
    python3 day9/scripts/insights.py trace 30 --run $L-d9-001
    python3 day9/scripts/insights.py lambda_health 30
@log in the output names the log group (account-id:group). Insights can lag the log line by a minute or two.
"""
import os
import sys
import time
from pathlib import Path

import boto3

QUERIES = Path(__file__).resolve().parents[1] / "queries"


def main():
    args = [a for a in sys.argv[1:]]
    run = None
    if "--run" in args:
        i = args.index("--run"); run = args[i + 1]; del args[i:i + 2]
    if not args or not (QUERIES / f"{args[0]}.query").exists():
        print(__doc__); print("saved queries: " + ", ".join(sorted(p.stem for p in QUERIES.glob("*.query")))); return 2
    learner = os.environ.get("L")
    if not learner:
        print("L is not set: source day9/scripts/env.sh <your-id>", file=sys.stderr); return 2
    minutes = float(args[1]) if len(args) > 1 else 20
    text = "\n".join(l for l in (QUERIES / f"{args[0]}.query").read_text().splitlines() if not l.startswith("#"))
    if "{run}" in text:
        if not run:
            print("this query needs --run <run-id>", file=sys.stderr); return 2
        text = text.replace("{run}", run)
    logs = boto3.client("logs")
    groups = [g for g in (f"/aws/lambda/accelya-m4-{learner}-processor", f"/ecs/accelya-m5-{learner}-enrich",
                          f"/aws/lambda/accelya-m8-{learner}-refund-decider")
              if logs.describe_log_groups(logGroupNamePrefix=g).get("logGroups")]
    now = int(time.time())
    qid = logs.start_query(logGroupNames=groups, startTime=now - int(minutes * 60), endTime=now,
                           queryString=text)["queryId"]
    while True:
        r = logs.get_query_results(queryId=qid)
        if r["status"] in ("Complete", "Failed", "Cancelled", "Timeout"):
            break
        time.sleep(1)
    if r["status"] != "Complete":
        print(f"query {r['status']}"); return 1
    for row in r["results"]:
        cells = []
        for c in row:
            if c["field"] == "@ptr":
                continue
            v = c["value"]
            if c["field"] == "@log":
                v = v.split(":", 1)[-1].replace(f"accelya-", "").replace(f"-{learner}-", " ")
            elif c["field"] == "@timestamp":
                v = v[11:19]
            cells.append(f"{c['field'].lstrip('@')}={v}")
        print("  " + "  ".join(cells))
    s = r.get("statistics", {})
    print(f"{len(r['results'])} row(s); scanned {int(s.get('recordsScanned', 0))} log lines in {len(groups)} group(s), "
          f"last {minutes:g} min")
    return 0


if __name__ == "__main__":
    sys.exit(main())
