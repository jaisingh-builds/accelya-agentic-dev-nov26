"""The determinism test (reference architecture §9), for the decider the capstone runs (day8/src/decider).
No AWS: the Day 8 fakes, and the REAL model code for the score.

Run the golden stream through the decider twice (fresh state each time), then replay the whole stream into the
first run's state. Assert:
  1. the decisions are identical to the expected file (day10/tests/golden/expected.json)
  2. the sha256 of the sorted distinct decisions is identical across all three runs, and anything the replay
     emits again (records that were never stored: R-INVALID, R-CONFLICT) is identical to the original
  3. no event has more than one terminal decision
"""
import hashlib
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "day8" / "tests"))
import _paths  # noqa: E402,F401  (Day 8 environment + import paths)
import handler as fn  # noqa: E402
from config import load_config  # noqa: E402
from emit import Emitter  # noqa: E402
from scorer import Scorer  # noqa: E402
from store import Store  # noqa: E402
from fakes import FakeContext, FakeDynamo, FakeFirehose, FakeS3, FakeSageMaker, FakeSns, capture  # noqa: E402

sys.path.insert(0, str(HERE))
from golden_events import stream  # noqa: E402

EXPECTED = HERE / "golden" / "expected.json"
CAP = capture(fn.logger)
KEYS = ("decision_id", "event_id", "decision", "refund_rule_id", "refund_amount", "currency", "ticket_number")


def fresh():
    """New, empty state for the decider: tables, streams, topic, bucket, endpoint."""
    fn.CFG = cfg = load_config()
    st = {"ddb": FakeDynamo(), "fh": FakeFirehose(), "sns": FakeSns(), "s3": FakeS3(), "sm": FakeSageMaker()}
    attach(st)
    return st


def attach(st):
    cfg = fn.CFG
    fn.firehose = st["fh"]
    fn.store = Store(st["ddb"], cfg.idempotency_table, cfg.ticket_table)
    fn.emitter = Emitter(st["fh"], st["sns"], st["s3"], cfg.decisions_stream, cfg.topic_arn, cfg.bucket, cfg.inference_stream)
    fn.scorer = Scorer(st["sm"], cfg.model_endpoint, cfg.model_version)


def run(st, records, prefix="g"):
    attach(st)
    for name, rec in records:
        rec = dict(rec, messageId=f"{prefix}-{rec['messageId']}")       # a replay arrives as NEW messages
        out = fn.handler({"Records": [rec]}, FakeContext())
        assert out == {"batchItemFailures": []}, f"{name}: {out}"
    return st


def distinct(st):
    """The decisions as downstream sees them: one per decision_id (repeats are identical by design)."""
    seen = {}
    for r in st["fh"].records:
        seen.setdefault(r["decision_id"], r)
    return sorted(({k: r.get(k) for k in KEYS} for r in seen.values()), key=lambda r: r["decision_id"])


def fingerprint(decisions):
    return hashlib.sha256(json.dumps(decisions, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class DeterminismTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        CAP.lines.clear()
        cls.first = distinct(run(fresh(), stream()))
        cls.second = distinct(run(fresh(), stream()))
        st = run(fresh(), stream())
        n_before = len(st["fh"].records)
        cls.replayed = distinct(run(st, stream(), prefix="rp"))
        known = {r["decision_id"]: r for r in cls.first}
        again = [{k: r.get(k) for k in KEYS} for r in st["fh"].records[n_before:]]
        # a replay may re-send a record nothing stored (R-INVALID, R-CONFLICT): allowed only if IDENTICAL to the original
        cls.new_on_replay = [r for r in again if known.get(r["decision_id"]) != r]
        cls.repeats_on_replay = len(again)

    def test_1_decisions_match_the_expected_file(self):
        expected = json.loads(EXPECTED.read_text())["decisions"]
        self.assertEqual(self.first, expected, "decisions differ from day10/tests/golden/expected.json")

    def test_2_same_fingerprint_twice_and_after_a_replay(self):
        fps = {fingerprint(self.first), fingerprint(self.second), fingerprint(self.replayed)}
        self.assertEqual(len(fps), 1, "the sorted decisions differ between runs")
        self.assertEqual(self.new_on_replay, [], "the replay emitted a decision that is new or differs from the original")

    def test_3_one_terminal_decision_per_event(self):
        per_event = {}
        for r in self.replayed:
            if r["decision_id"] == r["event_id"]:                      # a conflict carries its own id: not terminal
                per_event[r["event_id"]] = per_event.get(r["event_id"], 0) + 1
        self.assertEqual({e: n for e, n in per_event.items() if n > 1}, {})


if __name__ == "__main__":
    unittest.main()
