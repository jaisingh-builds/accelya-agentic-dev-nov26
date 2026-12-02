"""Lab 2: decide() against hand-written golden cases (day8/data/decide_cases.json). Pure: no AWS, no fakes needed."""
import json
import unittest

import _paths
from decide import decide                    # noqa: E402
from ref_data import load_ref                # noqa: E402

DATA = json.loads((_paths.ROOT / "day8" / "data" / "decide_cases.json").read_text())
REF = load_ref(_paths.SRC / "ref")


class DecideTests(unittest.TestCase):
    pass


def _make(case):
    def test(self):
        event = {**DATA["base_event"], **case["event"]}
        booking = {**DATA["base_booking"], **case["booking"]}
        before = json.dumps([event, booking, case["ticket"]], sort_keys=True)
        d = decide(event, dict(case["ticket"]), booking, REF)
        got = {"decision": d.decision, "refund_rule_id": d.refund_rule_id, "refund_amount": d.refund_amount,
               "new_state": d.new_state}
        self.assertEqual(got, case["expect"], case["why"])
        self.assertIsInstance(d.refund_amount, str, "money leaves decide() as a string")
        self.assertEqual(before, json.dumps([event, booking, case["ticket"]], sort_keys=True), "decide() must not mutate inputs")
    return test


for _c in DATA["cases"]:
    setattr(DecideTests, f"test_{_c['id']}", _make(_c))


class DeterminismTests(unittest.TestCase):
    def test_same_inputs_same_decision_ten_times(self):
        event, booking = DATA["base_event"], DATA["base_booking"]
        ticket = {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}
        self.assertEqual(len({decide(event, dict(ticket), booking, REF) for _ in range(10)}), 1)


if __name__ == "__main__":
    unittest.main()
