import copy
import gzip
import io
import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock, patch

import capstone_flow as flow
import common
import replay


class CapstoneTests(unittest.TestCase):
    def test_dry_plan_has_six_valid_distinct_ai_bookings(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        self.assertEqual(len(plan["events"]), 6)
        self.assertEqual(len({e["pnr"] for e in plan["events"]}), 6)
        self.assertTrue(all(e["airline_code"] == "AI" for e in plan["events"]))
        self.assertTrue(any(Decimal(e["fare_amount"]) >= Decimal("50000") for e in plan["events"]))

    def test_event_ids_stable_but_run_specific(self):
        first = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        same = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        other = flow.make_plan("chandra-d10-next", set(), date(2026, 12, 9))
        self.assertEqual(first, same)
        self.assertTrue({e["event_id"] for e in first["events"]}.isdisjoint(e["event_id"] for e in other["events"]))

    def test_previously_decided_tickets_excluded(self):
        first = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        used = {e["ticket_number"] for e in first["events"]}
        other = flow.make_plan("chandra-d10-next", used, date(2026, 12, 9))
        self.assertTrue(used.isdisjoint(e["ticket_number"] for e in other["events"]))

    def test_run_validation_rejects_long_or_sql_like_values(self):
        for value in ("", "x' OR 1=1", "a" * 40, "../run"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                common.validate_run(value)

    def test_no_six_bookings_fails_closed(self):
        with self.assertRaises(RuntimeError):
            flow.make_plan("chandra-d10-test", set(), date(2030, 1, 1))

    def test_manifest_must_account_for_all_six(self):
        good = {"file_route": "accepted", "balanced": True, "rows_in": 6,
                "validated": 6, "flagged": 0, "duplicates": 0, "quarantined": {}}
        flow.check_manifest(good)
        for changes in ({"balanced": False}, {"validated": 5}, {"duplicates": 1},
                        {"file_route": "quarantine"}, {"rows_in": 7}):
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                flow.check_manifest(dict(good, **changes))

    def test_canonical_fingerprint_is_order_independent(self):
        rows = [{"ticket_number": "098-0000000001", "version": Decimal(1)},
                {"ticket_number": "098-0000000002", "version": Decimal(2)}]
        self.assertEqual(common.fingerprint(rows), common.fingerprint(list(reversed(rows))))
        changed = copy.deepcopy(rows)
        changed[0]["version"] = Decimal(3)
        self.assertNotEqual(common.fingerprint(rows), common.fingerprint(changed))

    def test_duplicate_archive_deliveries_sent_once(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        envelopes = [{"correlation_id": plan["run"] + "-" + e["pnr"], "body": json.dumps(e)}
                     for e in plan["events"]]
        selected = replay.select_events(envelopes + envelopes, plan)
        self.assertEqual(len(selected), 6)

    def test_archive_same_id_different_body_rejected(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        ev = plan["events"][0]
        envelopes = [{"correlation_id": plan["run"] + "-" + ev["pnr"], "body": json.dumps(ev)},
                     {"correlation_id": plan["run"] + "-" + ev["pnr"],
                      "body": json.dumps(dict(ev, no_show_flag=True))}]
        with self.assertRaises(RuntimeError):
            replay.select_events(envelopes, plan)

    def test_archive_missing_event_rejected(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        with self.assertRaises(RuntimeError):
            replay.select_events([], plan)

    def test_other_run_archive_ignored(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        ev = plan["events"][0]
        with self.assertRaises(RuntimeError):
            replay.select_events([{"correlation_id": "other-run-" + ev["pnr"], "body": json.dumps(ev)}], plan)

    def test_task_exit_requires_enrich_and_zero(self):
        flow.check_task({"containers": [{"name": "enrich", "exitCode": 0}]})
        for task in ({"containers": []}, {"containers": [{"name": "enrich", "exitCode": 1}]},
                     {"containers": [{"name": "enrich"}]}):
            with self.subTest(task=task), self.assertRaises(RuntimeError):
                flow.check_task(task)

    def test_streaming_body_closed(self):
        body = io.BytesIO(b"example")
        s3 = unittest.mock.Mock()
        s3.get_object.return_value = {"Body": body}
        self.assertEqual(common.read_object(s3, "bucket", "key"), b"example")
        self.assertTrue(body.closed)

    def test_dry_run_never_creates_aws_client(self):
        with patch("boto3.client", side_effect=AssertionError("AWS must not be called")):
            with patch.dict("os.environ", {"L": "chandra"}):
                with patch("capstone_flow.date", wraps=date) as clock:
                    clock.today.return_value = date(2026, 12, 9)
                    self.assertEqual(flow.main(["--run", "chandra-d10-test", "--dry-run"]), 0)

    def test_json_records_gzip_and_plain_pages(self):
        s3 = Mock()
        s3.get_paginator.return_value.paginate.return_value = [
            {"Contents": [{"Key": "archive/a.gz", "Size": 10}]},
            {"Contents": [{"Key": "archive/b", "Size": 10}, {"Key": "archive/", "Size": 0}]}]
        bodies = [io.BytesIO(gzip.compress(b'{"message_id":"a"}\n')),
                  io.BytesIO(b'{"message_id":"b"}\n')]
        s3.get_object.side_effect = [{"Body": b} for b in bodies]
        self.assertEqual(list(common.json_records(s3, "bucket", "archive/")),
                         [{"message_id": "a"}, {"message_id": "b"}])
        self.assertTrue(all(b.closed for b in bodies))

    def test_table_scan_paginates_consistently(self):
        ddb = Mock()
        ddb.get_paginator.return_value.paginate.return_value = [{"Items": [{"event_id": {"S": "a"}}]},
                                                               {"Items": [{"event_id": {"S": "b"}}]}]
        self.assertEqual(len(common.table_rows(ddb, "idem")), 2)
        ddb.get_paginator.return_value.paginate.assert_called_once_with(TableName="idem", ConsistentRead=True)

    def test_snapshot_waits_for_emission_and_delivery(self):
        with patch.dict("os.environ", {"IDEM": "idem", "TICKETS": "tickets", "B": "bucket"}), \
                patch("replay.table_rows", side_effect=[[{"event_id": {"S": "a"}, "emitted": {"BOOL": False}}], []]), \
                patch("replay.json_records", return_value=[{"event_id": "a"}]):
            self.assertIsNone(replay.snapshot(Mock(), Mock(), {"a"}))

    def test_outcomes_require_each_event_not_total_log_count(self):
        logs = Mock()
        line = {"message": "refund.duplicate_skipped", "correlation_id": "replay-test-ABC123", "event_id": "a"}
        logs.get_paginator.return_value.paginate.return_value = [{"events": [
            {"message": json.dumps(line)}, {"message": json.dumps(line)}]}]
        self.assertIsNone(replay.replay_outcomes(logs, "group", "replay-test", 0, {"a", "b"}))
        self.assertEqual(replay.replay_outcomes(logs, "group", "replay-test", 0, {"a"}), ["a"])

    def test_full_flow_with_mocked_aws(self):
        s3, ecs, ddb = Mock(), Mock(), Mock()
        ddb.get_paginator.return_value.paginate.return_value = [{"Items": []}]
        manifest = {"file_route": "accepted", "balanced": True, "rows_in": 6,
                    "validated": 6, "flagged": 0, "duplicates": 0, "quarantined": {}}
        s3.get_object.side_effect = lambda **kw: {"Body": io.BytesIO(json.dumps(manifest).encode())}
        ecs.run_task.return_value = {"tasks": [{"taskArn": "task/mock-task"}]}
        ecs.describe_tasks.return_value = {"tasks": [{"containers": [{"name": "enrich", "exitCode": 0}]}]}
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.status = 200
        env = {name: name.lower() for name in ("B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "EP", "KEY", "TICKETS", "IDEM")}
        env.update(L="chandra", API="https://example.invalid/cancellations")
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", env), \
                patch("capstone_flow.RUNS", Path(folder)), \
                patch("capstone_flow.client", side_effect=lambda name: {"s3": s3, "ecs": ecs, "dynamodb": ddb}[name]), \
                patch("capstone_flow.datetime", wraps=datetime) as clock, \
                patch("capstone_flow.subprocess.run") as warm, \
                patch("capstone_flow.urllib.request.urlopen", return_value=response) as post, \
                patch("capstone_flow.log"):
            clock.now.return_value = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
            flow.execute("chandra-d10-test")
            saved = json.loads((Path(folder) / "chandra-d10-test.json").read_text())
            self.assertEqual(len(saved["sent_event_ids"]), 6)
            self.assertEqual(saved["status"], "sent_pending_live_verification")
            self.assertEqual(post.call_count, 6)
            self.assertEqual(s3.copy_object.call_count, 1)
            self.assertEqual(warm.call_count, 1)
            self.assertEqual(ecs.run_task.call_args.kwargs["overrides"]["containerOverrides"][0]["environment"][0]["value"],
                             "chandra-d10-test-job")
            with self.assertRaises(RuntimeError):
                flow.execute("chandra-d10-test")

    def test_full_replay_with_mocked_aws(self):
        plan = flow.make_plan("chandra-d10-test", set(), date(2026, 12, 9))
        expected = {e["event_id"] for e in plan["events"]}
        plan["sent_event_ids"] = sorted(expected)
        envelopes = [{"correlation_id": plan["run"] + "-" + e["pnr"], "body": json.dumps(e)} for e in plan["events"]]
        sqs = Mock()
        stable = {"idempotency": {"count": 6, "sha256": "stable"}}
        env = {"B": "bucket", "Q": "queue", "IDEM": "idem", "TICKETS": "tickets", "FN": "decider", "L": "chandra"}
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", env), \
                patch("replay.RUNS", Path(folder)), patch("replay.client", return_value=sqs), \
                patch("replay.snapshot", return_value=stable), patch("replay.json_records", return_value=envelopes), \
                patch("replay.replay_outcomes", return_value=sorted(expected)), \
                patch("replay.time.sleep"), patch("replay.log"):
            common.save(Path(folder) / (plan["run"] + ".json"), plan)
            replay.execute(plan["run"], 180)
            calls = sqs.send_message.call_args_list
            self.assertEqual(len(calls), 6)
            self.assertEqual(len({c.kwargs["MessageDeduplicationId"] for c in calls}), 6)
            self.assertEqual({json.loads(c.kwargs["MessageBody"])["event_id"] for c in calls}, expected)
            for call in calls:
                self.assertEqual(call.kwargs["MessageGroupId"], json.loads(call.kwargs["MessageBody"])["pnr"])
            proofs = list(Path(folder).glob("*-replay-*.json"))
            self.assertEqual(len(proofs), 1)
            self.assertEqual(json.loads(proofs[0].read_text())["status"], "UNCHANGED")


if __name__ == "__main__":
    unittest.main()
