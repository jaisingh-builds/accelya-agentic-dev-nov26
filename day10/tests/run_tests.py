#!/usr/bin/env python3
"""Day 10 scoreboard: the determinism test (reference architecture §9). No AWS account needed.

    python3 day10/tests/run_tests.py
It tests the decider in day8/src/decider: after deploy_estate.sh that is the reviewed Day 8 solution.
"""
import io
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main():
    try:
        import test_determinism
    except Exception as e:                                          # the starter decider can't even be imported
        print(f"  FAIL  determinism 0/3  cannot import the decider: {type(e).__name__}: {str(e)[:120]}")
        print("        run bash day9/scripts/deploy_estate.sh <your-id> first: it puts the reviewed decider in day8/")
        print("Day 10: determinism 0/3  ->  NOT READY")
        return 1
    suite = unittest.defaultTestLoader.loadTestsFromModule(test_determinism)
    names = sorted(t.id().rsplit(".", 1)[-1] for s in suite for t in s)
    res = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
    bad = {t.id().rsplit(".", 1)[-1]: m for t, m in res.failures + res.errors}
    for n in names:
        print(f"  {'FAIL' if n in bad else 'PASS'}  {n}" + (f"\n        {bad[n].strip().splitlines()[-1][:160]}" if n in bad else ""))
    ok = len(names) - len(bad)
    print(f"Day 10: determinism {ok}/{len(names)}  ->  " + ("DETERMINISTIC" if not bad else "NOT READY"))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
