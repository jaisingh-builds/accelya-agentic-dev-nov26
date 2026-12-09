"""Local tests for the capstone code. No AWS account needed.

    python3 day10/capstone/test_capstone.py

capstone_flow: six distinct single-ticket PNRs, the right story mix, rows that pass the Module 4 rules, events that
match the shared schema. replay: archive parsing, original-vs-replay filtering, an order-independent fingerprint.
The date is fixed (9 Dec 2026), so the result does not drift as the bookings' departure dates pass.
"""
import gzip
import json
import re
import sys
import unittest
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import capstone_flow as flow   # noqa: E402
import replay                  # noqa: E402

try:
    import fastjsonschema      # noqa: F401
    HAVE_SCHEMA = True
except ImportError:
    HAVE_SCHEMA = False

TODAY = date(2026, 12, 9)
RUN = "snehal-d10-001"
BOOKINGS, RULES, POLICY = flow.load_reference()
THRESHOLD = Decimal(POLICY["high_value_threshold"]["INR"])


def picks(run=RUN, used=frozenset()):
    return flow.pick_bookings(BOOKINGS, RULES, POLICY, run, TODAY, used)


class TestPicks(unittest.TestCase):
    def test_six_tickets_one_per_pnr(self):
        p = picks()
        self.assertEqual(len(p), 6)
        self.assertEqual(len({b["pnr"] for _, _, b in p}), 6)
        self.assertEqual(len({t for _, t, _ in p}), 6)
        self.assertTrue(all(sum(1 for x in BOOKINGS.values() if x["pnr"] == b["pnr"]) == 1 for _, _, b in p))

    def test_story_mix_and_money(self):
        p = picks()
        self.assertEqual(Counter(s for s, _, _ in p), {"highvalue": 1, "flex": 3, "saver": 2})
        for story, _, b in p:
            refund = flow.refund_of(b, RULES)
            self.assertEqual(b["airline_code"], "AI")
            self.assertEqual(b["currency"], "INR")
            self.assertGreaterEqual(b["journey_date"], "2026-12-16")
            self.assertEqual(refund >= THRESHOLD, story == "highvalue", story)

    def test_deterministic_and_skips_used_tickets(self):
        self.assertEqual(picks(), picks())
        first = {t for _, t, _ in picks()}
        self.assertTrue(first.isdisjoint({t for _, t, _ in picks(used=first)}))

    def test_no_booking_left_is_an_error_not_a_short_run(self):
        everything = frozenset(BOOKINGS)
        with self.assertRaises(flow.FlowError):
            picks(used=everything)


class TestFileAndEvents(unittest.TestCase):
    def setUp(self):
        self.picks = picks()
        self.rows = flow.build_rows(self.picks, TODAY)

    def test_rows_use_the_module_4_columns_and_pass_its_rules(self):
        self.assertEqual(list(self.rows[0]), flow.COLUMNS)
        self.assertTrue(all(r["issue_date"] == "2026-12-09" and r["agency_iata"].isdigit() and len(r["agency_iata"]) == 8
                            for r in self.rows))
        flow.validate_locally(self.rows, TODAY)               # raises FlowError if any row would be quarantined

    def test_a_bad_row_is_caught_before_upload(self):
        bad = [dict(self.rows[0], fare_amount="-5.00")] + self.rows[1:]
        with self.assertRaises(flow.FlowError):
            flow.validate_locally(bad, TODAY)

    def test_file_name_carries_the_business_date(self):
        name = f"ticket_issue_AI_{TODAY.isoformat()}_{RUN}.csv"
        sys.path.insert(0, str(flow.PROCESSOR))
        from validator import business_date
        self.assertEqual(business_date(name), TODAY)

    def test_events_carry_the_booking_fare_and_no_passenger_fields(self):
        now = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)
        for _, t, b in self.picks:
            ev = flow.cancellation_event(t, b, now)
            self.assertEqual(ev["fare_amount"], b["fare_amount"])
            self.assertEqual(ev["cancellation_timestamp"], "2026-12-09T10:00:00Z")
            self.assertRegex(ev["event_id"], r"^[A-Za-z0-9-]{1,40}$")
            self.assertFalse({"passenger_name", "contact_email"} & ev.keys())

    @unittest.skipUnless(HAVE_SCHEMA, "pip install -r requirements.txt (fastjsonschema) to check events against the schema")
    def test_events_match_the_shared_schema(self):
        now = datetime(2026, 12, 9, 10, 0, 0, tzinfo=timezone.utc)
        flow.check_schema([flow.cancellation_event(t, b, now) for _, t, b in self.picks])
        with self.assertRaises(flow.FlowError):
            flow.check_schema([dict(flow.cancellation_event(*self.picks[0][1:], now), pnr="bad")])


class TestReplayHelpers(unittest.TestCase):
    def line(self, cid, event_id, pnr="ABC123"):
        return {"message_id": "m", "correlation_id": cid, "sent_timestamp": "1", "message_group_id": pnr,
                "body": json.dumps({"event_id": event_id, "pnr": pnr})}

    def test_parse_lines_reads_gzip_and_plain(self):
        data = (json.dumps({"a": 1}) + "\n" + json.dumps({"a": 2}) + "\n").encode()
        self.assertEqual(replay.parse_lines(data), [{"a": 1}, {"a": 2}])
        self.assertEqual(replay.parse_lines(gzip.compress(data)), [{"a": 1}, {"a": 2}])

    def test_originals_skip_replays_other_runs_and_duplicates(self):
        lines = [self.line(f"{RUN}-AAAAAA", "evt-1", "AAAAAA"), self.line(f"{RUN}-AAAAAA-replay", "evt-1", "AAAAAA"),
                 self.line(f"{RUN}-BBBBBB", "evt-2", "BBBBBB"), self.line(f"{RUN}-BBBBBB", "evt-2", "BBBBBB"),
                 self.line("other-d10-009-CCCCCC", "evt-3", "CCCCCC"), {"correlation_id": f"{RUN}-X", "body": "not json"}]
        got = replay.originals(lines, RUN)
        self.assertEqual(sorted(got), ["evt-1", "evt-2"])
        self.assertEqual(got["evt-1"][0], "AAAAAA")

    def test_digest_ignores_order_and_sees_a_change(self):
        a, b = [("e1", 1), ("e2", 2)], [("e2", 2), ("e1", 1)]
        self.assertEqual(replay.digest(a), replay.digest(b))
        self.assertNotEqual(replay.digest(a), replay.digest(a + [("e3", 3)]))


class TestLogShape(unittest.TestCase):
    def test_log_line_meets_the_contract_keys(self):
        import io
        from contextlib import redirect_stdout
        from capstone_common import log
        buf = io.StringIO()
        with redirect_stdout(buf):
            log("INFO", "raw.uploaded", RUN, boundary="flow->s3(raw)", record_count=6)
        rec = json.loads(buf.getvalue())
        for k in ("ts", "level", "service", "correlation_id", "boundary", "message"):
            self.assertIn(k, rec)
        self.assertRegex(rec["message"], r"^[a-z0-9_]+(\.[a-z0-9_]+){1,3}$")
        self.assertRegex(rec["boundary"], r"^(internal|[a-z0-9_]+(\([a-z0-9_]+\))?->[a-z0-9_]+(\([a-z0-9_]+\))?)$")
        self.assertRegex(rec["service"], r"^accelya-m\d{1,2}-[a-z0-9-]{1,40}$")


if __name__ == "__main__":
    unittest.main(verbosity=2)
