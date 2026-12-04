#!/usr/bin/env python3
"""Day 9 scoreboard: is day9/template.yaml ready to deploy? No AWS account needed.

    python3 day9/tests/run_tests.py                       # your template
    python3 day9/tests/run_tests.py path/to/template.yaml # another one (e.g. a teammate's, in review)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_observability as c  # noqa: E402


def main():
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else c.TEMPLATE
    try:
        tpl = c.load(path)
    except Exception as e:
        print(f"  FAIL  {path}: not valid YAML: {str(e)[:160]}")
        return 1
    dash, alarms = c.check_dashboard(tpl), c.check_alarms(tpl)
    print("Dashboard")
    for name, ok, why in dash:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"\n        {why}" if why and not ok else ""))
    print("Alarms")
    for name, ok, why in alarms:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"\n        missing: {why}" if why and not ok else ""))
    d, a = sum(ok for _, ok, _ in dash), sum(ok for _, ok, _ in alarms)
    ready = d == len(dash) and a == len(alarms)
    print(f"Day 9: dashboard {d}/{len(dash)}, alarms {a}/{len(alarms)} -> "
          + ("READY TO DEPLOY" if ready else "NOT READY"))
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())
