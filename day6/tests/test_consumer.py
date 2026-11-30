"""The consumer through its real handler: archive first, correlation from attributes, data vs deployment errors,
FIFO partial batches per PNR, and contract-conformant logs."""
import json
import subprocess
import sys
import tempfile
import unittest

import _paths
import handler as fn                                                       # noqa: E402
from config import load_config                                             # noqa: E402
from fakes import FakeContext, FakeFirehose, capture, event_body, sqs_record  # noqa: E402

CAP = capture(fn.logger)
CHECKER = _paths.ROOT / "day2" / "scripts" / "check_logs.py"


class ConsumerTests(unittest.TestCase):
    def setUp(self):
        CAP.lines.clear()
        fn.firehose = self.fh = FakeFirehose()
        fn.CFG = load_config()

    def run_batch(self, records):
        return fn.handler({"Records": records}, FakeContext())

    def lines(self):
        return [json.loads(x) for x in CAP.lines]

    def msgs(self, name):
        return [x for x in self.lines() if x["message"] == name]

    def test_accepted_event_is_logged_with_its_identifiers(self):
        out = self.run_batch([sqs_record(event_body())])
        self.assertEqual(out, {"batchItemFailures": []})
        acc = self.msgs("event.accepted")
        self.assertEqual(len(acc), 1)
        self.assertEqual((acc[0]["event_id"], acc[0]["pnr"], acc[0]["message_id"]), ("evt-QX7P2L-01", "QX7P2L", "m-01"))

    def test_archive_runs_once_with_every_raw_record_before_any_record_logic(self):
        recs = [sqs_record(event_body(n=1), mid="m-01"), sqs_record("not json", mid="m-02")]
        self.run_batch(recs)
        self.assertEqual(len(self.fh.batches), 1)
        self.assertEqual([x["message_id"] for x in self.fh.archived()], ["m-01", "m-02"])
        self.assertEqual(self.fh.archived()[1]["body"], "not json")       # raw, exactly as received
        names = [x["message"] for x in self.lines()]
        self.assertLess(names.index("batch.archived"), min(names.index("event.accepted"), names.index("event.rejected")))

    def test_archive_failure_raises_and_processes_nothing(self):
        self.fh.fail_always = True
        with self.assertRaises(Exception):
            self.run_batch([sqs_record(event_body())])
        self.assertEqual(self.msgs("event.accepted"), [])
        self.assertEqual(len(self.msgs("batch.archive_failed")), 1)

    def test_archive_retries_failed_entries_once(self):
        self.fh.fail_entries = 1
        self.run_batch([sqs_record(event_body(n=1), mid="m-01"), sqs_record(event_body(n=2), mid="m-02")])
        self.assertEqual(sorted(x["message_id"] for x in self.fh.archived()), ["m-01", "m-02"])

    def test_correlation_id_comes_from_the_message_attribute_not_the_body(self):
        self.run_batch([sqs_record(event_body(correlation_id="from-the-body"), cid="test-d6-007")])
        self.assertEqual({x["correlation_id"] for x in self.lines()}, {"test-d6-007"})
        self.assertEqual(self.fh.archived()[0]["correlation_id"], "test-d6-007")

    def test_missing_attribute_mints_an_m6_id_and_warns(self):
        self.run_batch([sqs_record(event_body(), cid=None)])
        warn = self.msgs("correlation_id.missing")
        self.assertEqual(len(warn), 1)
        self.assertEqual(warn[0]["level"], "WARNING")
        self.assertTrue(self.msgs("event.accepted")[0]["correlation_id"].startswith("m6-"))

    def test_malformed_event_is_rejected_and_not_retried(self):
        out = self.run_batch([sqs_record(event_body(fare_amount=8450.0))])
        self.assertEqual(out, {"batchItemFailures": []})
        rej = self.msgs("event.rejected")
        self.assertEqual((rej[0]["level"], rej[0]["error_code"]), ("WARNING", "schema"))

    def test_not_json_is_rejected(self):
        self.run_batch([sqs_record("{not json")])
        self.assertEqual(self.msgs("event.rejected")[0]["error_code"], "not_json")

    def test_unsupported_version_returns_that_record_and_the_rest_of_its_pnr_only(self):
        recs = [sqs_record(event_body("QX7P2L", 1), group="QX7P2L", mid="a1"),
                sqs_record(event_body("LM4K8D", 1), group="LM4K8D", mid="b1"),
                sqs_record(event_body("QX7P2L", 2, version="1.1"), group="QX7P2L", mid="a2"),
                sqs_record(event_body("LM4K8D", 2), group="LM4K8D", mid="b2"),
                sqs_record(event_body("QX7P2L", 3), group="QX7P2L", mid="a3")]
        out = self.run_batch(recs)
        self.assertEqual(sorted(f["itemIdentifier"] for f in out["batchItemFailures"]), ["a2", "a3"])
        self.assertEqual([x["message_id"] for x in self.msgs("event.accepted")], ["a1", "b1", "b2"])
        err = self.msgs("event.unsupported_version")
        self.assertEqual((err[0]["level"], err[0]["error_type"], err[0]["error_code"]), ("ERROR", "UnsupportedSchemaVersion", "1.1"))

    def test_accepting_1_1_in_config_unblocks_the_pnr(self):
        fn.CFG = load_config({"LEARNER_ID": "test", "ARCHIVE_STREAM": "s", "ACCEPTED_SCHEMA_VERSIONS": "1.0,1.1"})
        out = self.run_batch([sqs_record(event_body(n=2, version="1.1"), mid="a2"), sqs_record(event_body(n=3), mid="a3")])
        self.assertEqual(out, {"batchItemFailures": []})
        self.assertEqual(len(self.msgs("event.accepted")), 2)

    def test_lines_pass_the_logging_contract_checker(self):
        self.run_batch([sqs_record(event_body(n=1), mid="a1"), sqs_record("{bad", mid="a2"),
                        sqs_record(event_body(n=3, version="1.1"), mid="a3")])
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("\n".join(CAP.lines) + "\n")
        r = subprocess.run([sys.executable, str(CHECKER), f.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-600:])

    def test_no_payload_value_is_logged(self):
        self.run_batch([sqs_record(event_body(fare_amount="61234.56"))])
        text = "\n".join(CAP.lines)
        for value in ("61234.56", "Ananya Rao", "ananya.rao@example.com", "BOM-DEL", "2026-12-05"):
            self.assertNotIn(value, text)

    def test_each_record_and_each_warm_invocation_carry_their_own_correlation_id(self):
        self.run_batch([sqs_record(event_body("QX7P2L", 1), cid="test-d6-101", mid="a1"),
                        sqs_record(event_body("LM4K8D", 1), group="LM4K8D", cid="test-d6-102", mid="b1")])
        self.run_batch([sqs_record(event_body("ZT9W3E", 1), group="ZT9W3E", cid="test-d6-103", mid="c1")])
        acc = {x["message_id"]: x["correlation_id"] for x in self.msgs("event.accepted")}
        self.assertEqual(acc, {"a1": "test-d6-101", "b1": "test-d6-102", "c1": "test-d6-103"})
        self.assertEqual({x.get("learner_id") for x in self.lines()}, {"test"})

    def test_error_line_has_error_type_and_no_traceback(self):
        self.run_batch([sqs_record(event_body(version="1.1"))])
        err = self.msgs("event.unsupported_version")[0]
        self.assertIn("error_type", err)
        self.assertNotIn("Traceback", "\n".join(CAP.lines))
        self.assertFalse({"exception", "stack_trace", "location"} & set(err))


if __name__ == "__main__":
    unittest.main()
