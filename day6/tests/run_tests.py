#!/usr/bin/env python3
"""Day 6 scoreboard: the event contract (Lab 2) + the consumer (Lab 3).

    python3 day6/tests/run_tests.py          # summary
    python3 day6/tests/run_tests.py -v       # plus the failure detail
"""
import io
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def main():
    verbose = "-v" in sys.argv
    sys.path.insert(0, str(HERE))
    sc = subprocess.run([sys.executable, str(ROOT / "day6" / "scripts" / "check_schema.py")], capture_output=True, text=True)
    last = (sc.stdout.strip().splitlines() or ["schema: not run"])[-1]
    print(f"  {'PASS' if sc.returncode == 0 else 'FAIL'}  contract    {last}")
    if sc.returncode and verbose:
        print("\n".join("        " + l for l in sc.stdout.splitlines() if "✗" in l))
    total = passed = 0
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName("test_consumer")
        n = suite.countTestCases()
        res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        passed = max(0, res.testsRun - len(res.failures) - len(res.errors) - len(res.skipped))
        total = n
        print(f"  {'PASS' if passed == n else 'FAIL'}  consumer    {passed}/{n}")
        for test, tb in (res.failures + res.errors)[: (None if verbose else 3)]:
            lastl = [l for l in tb.strip().splitlines() if l.strip()][-1]
            print(f"        {test.id().split('.')[-1]}: {lastl[:150]}")
    except Exception as e:
        total = 14
        print(f"  FAIL  consumer    0/{total}  cannot import handler: {type(e).__name__}: {str(e)[:110]}")
    ok = sc.returncode == 0 and passed == total and total > 0
    print(f"\nDay 6: consumer {passed}/{total}, {last}  ->  {'READY TO DEPLOY' if ok else 'keep going'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
