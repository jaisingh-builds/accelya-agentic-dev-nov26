#!/usr/bin/env python3
"""Day 8 scoreboard: decide() (given, Day 7) + risk.py (Lab 3) + the decider with the model (Lab 4). No AWS account needed.

    python3 day8/tests/run_tests.py          # summary
    python3 day8/tests/run_tests.py -v       # plus every failure
"""
import io
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXPECTED = {"test_decide": 24, "test_risk": 23, "test_handler": 35}
LABEL = {"test_decide": "decide  ", "test_risk": "risk    ", "test_handler": "decider "}


def run(module, verbose):
    n = EXPECTED[module]
    try:
        suite = unittest.defaultTestLoader.loadTestsFromName(module)
        n = suite.countTestCases()
        res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    except Exception as e:
        print(f"  FAIL  {LABEL[module]}  0/{n}  cannot import: {type(e).__name__}: {str(e)[:110]}")
        return 0, n
    passed = max(0, res.testsRun - len(res.failures) - len(res.errors) - len(res.skipped))
    print(f"  {'PASS' if passed == n else 'FAIL'}  {LABEL[module]}  {passed}/{n}")
    for test, tb in (res.failures + res.errors)[: (None if verbose else 3)]:
        last = [line for line in tb.strip().splitlines() if line.strip()][-1]
        print(f"        {test.id().split('.')[-1]}: {last[:150]}")
    return passed, n


def main():
    verbose = "-v" in sys.argv
    sys.path.insert(0, str(HERE))
    d_pass, d_n = run("test_decide", verbose)
    r_pass, r_n = run("test_risk", verbose)
    h_pass, h_n = run("test_handler", verbose)
    ok = d_pass == d_n and r_pass == r_n and h_pass == h_n
    print(f"\nDay 8: decide {d_pass}/{d_n}, risk {r_pass}/{r_n}, decider {h_pass}/{h_n}  ->  "
          f"{'READY TO DEPLOY' if ok else 'keep going'}")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
