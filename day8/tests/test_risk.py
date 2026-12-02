"""Lab 3: risk.py against golden cases (day8/data/risk_cases.json). Pure: no AWS, no fakes, no model needed."""
import json
import unittest

import _paths
import risk                                  # noqa: E402
from decide import Decision                  # noqa: E402
from ref_data import load_ref                # noqa: E402

DATA = json.loads((_paths.ROOT / "day8" / "data" / "risk_cases.json").read_text())
REF = load_ref(_paths.SRC / "ref")


class RiskTests(unittest.TestCase):
    pass


def _make(case):
    def test(self):
        kind = case["kind"]
        if kind == "features":
            event = {**DATA["base_event"], **case["event"]}
            booking = {**DATA["base_booking"], **case["booking"]}
            before = json.dumps([event, booking], sort_keys=True)
            got = risk.features(event, booking, case["refund_amount"], REF)
            self.assertEqual(got, case["expect"], case["why"])
            self.assertEqual([type(got[k]).__name__ for k in ("family_business", "family_saver")], ["int", "int"])
            self.assertEqual(before, json.dumps([event, booking], sort_keys=True), "features() must not mutate inputs")
        elif kind == "recommend":
            score = float(case["score"]) if isinstance(case["score"], str) else case["score"]
            self.assertEqual(risk.recommend(score, REF.policy["risk_bands"]), case["expect"], case["why"])
        elif kind == "apply":
            d = Decision(**case["decision"])
            if "error" in case["expect"]:
                with self.assertRaises(ValueError, msg=case["why"]):
                    risk.apply(d, case["recommendation"])
                return
            self.assertEqual(risk.apply(d, case["recommendation"])._asdict(), case["expect"], case["why"])
        else:
            self.assertIs(risk.should_score(Decision(**case["decision"])), case["expect"], case["why"])
    return test


for _c in DATA["cases"]:
    setattr(RiskTests, f"test_{_c['id']}", _make(_c))


if __name__ == "__main__":
    unittest.main()
