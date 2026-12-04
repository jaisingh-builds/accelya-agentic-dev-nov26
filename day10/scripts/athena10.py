#!/usr/bin/env python3
"""Lab 2: run a capstone query (day10/sql/*.sql) for ONE run in your m10 workgroup, and print the result.

    python3 day10/scripts/athena10.py day10/sql/11_reconcile.sql --run $L-d10-001
    python3 day10/scripts/athena10.py -e "SELECT count(*) FROM decisions" --run $L-d10-001
{run} in the SQL becomes the run id (a correlation_id prefix). Database $DB10, workgroup $WG10 (100 MB scan cut-off).
Exit 0 = SUCCEEDED; 1 = FAILED/CANCELLED (the reason is printed). Day 5's runner does the work.
"""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "day5" / "scripts"))
from athena import run  # noqa: E402


def main():
    args = sys.argv[1:]
    if "--run" not in args or len(args) < 3:
        print(__doc__); return 2
    i = args.index("--run"); runid = args[i + 1]; del args[i:i + 2]
    if not re.fullmatch(r"[A-Za-z0-9-]+", runid):
        print("run id: letters, digits and hyphens only"); return 2
    sql = args[1] if args[0] == "-e" else Path(args[0]).read_text()
    wg, db = os.environ.get("WG10"), os.environ.get("DB10")
    if not (wg and db):
        print("WG10 / DB10 not set: source day10/scripts/env.sh <your-id>"); return 2
    sql = "\n".join(l for l in sql.splitlines() if not l.lstrip().startswith("--")).replace("{run}", runid).strip().rstrip(";")
    q, rows = run(sql, wg, db)
    st, stats = q["Status"], q.get("Statistics", {})
    widths = [max(len(r[j]) for r in rows) for j in range(len(rows[0]))] if rows else []
    for r in rows[:60]:
        print("  " + "  ".join(c.ljust(widths[j]) for j, c in enumerate(r)).rstrip())
    n = max(len(rows) - 1, 0)
    print(f"{st['State']}  rows={n}  scanned={stats.get('DataScannedInBytes', 0)} bytes  id={q['QueryExecutionId']}")
    if st["State"] != "SUCCEEDED":
        print("reason:", st.get("StateChangeReason", "?"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
