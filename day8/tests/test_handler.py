"""Lab 4: the decider through its real handler, with in-memory DynamoDB, Firehose, SNS, S3 and SageMaker Runtime.
Day 7's behaviour still holds (idempotency, commit, emit + mark, conflicts, staleness, quarantine, retries, partial
batches), and step 5e now asks the model: only for an APPROVE, within a time budget, falling back to R-NOMODEL,
with an EMF metric on the inference line and logs that conform to contract v1.3."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest

from botocore.exceptions import ClientError, ReadTimeoutError

import _paths
import handler as fn                                                         # noqa: E402
from config import load_config                                               # noqa: E402
from emit import Emitter                                                     # noqa: E402
from scorer import Scorer                                                    # noqa: E402
from store import Store                                                      # noqa: E402
from fakes import (FakeContext, FakeDynamo, FakeFirehose, FakeS3, FakeSageMaker, FakeSns, capture,  # noqa: E402
                   event_body, event_dict, sqs_record, ticket_of)

CAP = capture(fn.logger)
CHECKER = _paths.ROOT / "day2" / "scripts" / "check_logs.py"
sys.path.insert(0, str(CHECKER.parent))
import check_logs                                                            # noqa: E402
FEATURES = {"amount_ratio", "log_hours", "family_business", "family_saver"}
FLEX = ticket_of("Y", below=40000)
SAVER = ticket_of("K")
BIG = ticket_of("J", at_least=55000)
MISSING = "098-9900000001"


class DeciderTests(unittest.TestCase):
    def setUp(self):
        CAP.lines.clear()
        fn.CFG = cfg = load_config()
        self.ddb, self.fh, self.sns, self.s3 = FakeDynamo(), FakeFirehose(), FakeSns(), FakeS3()
        fn.firehose = self.fh
        fn.store = Store(self.ddb, cfg.idempotency_table, cfg.ticket_table)
        fn.emitter = Emitter(self.fh, self.sns, self.s3, cfg.decisions_stream, cfg.topic_arn, cfg.bucket,
                             cfg.inference_stream)
        self.sm = FakeSageMaker()
        fn.scorer = Scorer(self.sm, cfg.model_endpoint, cfg.model_version)

    # ---------- helpers ----------
    def run_batch(self, records):
        return fn.handler({"Records": records}, FakeContext())

    def lines(self):
        return [json.loads(x) for x in CAP.lines]

    def msgs(self, name):
        return [x for x in self.lines() if x["message"] == name]

    def failed(self, out):
        return [f["itemIdentifier"] for f in out["batchItemFailures"]]

    def idem(self, event_id):
        return self.ddb.tables.get(load_config().idempotency_table, {}).get(event_id)

    def ticket(self, t):
        return self.ddb.tables.get(load_config().ticket_table, {}).get(t)

    # ---------- the happy path ----------
    def test_new_event_is_decided_committed_emitted_and_marked(self):
        out = self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(out, {"batchItemFailures": []})
        dec = self.msgs("refund.decided")
        self.assertEqual([(d["decision"], d["refund_rule_id"]) for d in dec], [("APPROVE", "R-FLEX")])
        self.assertEqual(self.ticket(FLEX)["state"]["S"], "REFUNDED")
        self.assertEqual(self.ticket(FLEX)["version"]["N"], "1")
        self.assertTrue(self.idem(event_dict(FLEX)["event_id"])["emitted"]["BOOL"], "5h: emitted=true after the emit")
        rec = self.fh.records[0]
        self.assertEqual(rec["decision_id"], rec["event_id"])
        self.assertEqual(rec["refund_amount"], event_dict(FLEX)["fare_amount"])
        self.assertEqual(set(rec["pins"]), {"rules_sha256", "ref_data_sha256", "code_version", "model_version"})
        self.assertEqual(rec["pins"]["code_version"], "abc1234")
        self.assertEqual(len(self.sns.published), 1)

    def test_decision_record_never_carries_names_or_emails(self):
        self.run_batch([sqs_record(event_body(FLEX))])
        blob = json.dumps(self.fh.records) + json.dumps(self.sns.published)
        self.assertNotIn("Ananya", blob)
        self.assertNotIn("example.com", blob)

    def test_manual_review_notification_is_filterable_and_masked(self):
        self.run_batch([sqs_record(event_body(BIG))])
        note = self.sns.published[0]
        self.assertEqual(note["attributes"]["decision"]["StringValue"], "MANUAL_REVIEW")
        self.assertEqual(note["message"]["refund_rule_id"], "R-HIGHVALUE")
        self.assertTrue(note["message"]["pnr"].endswith("****"))
        self.assertNotIn("refund_amount", note["message"])

    # ---------- 5b: idempotency ----------
    def test_redelivery_of_the_same_payload_is_skipped(self):
        body = event_body(FLEX)
        self.run_batch([sqs_record(body, mid="m-01")])
        self.run_batch([sqs_record(body, mid="m-02", receive=1)])     # a replay: new message id, same event
        self.assertEqual(len(self.msgs("refund.duplicate_skipped")), 1)
        self.assertEqual(len(self.fh.records), 1, "a duplicate must not emit a second decision")
        self.assertEqual(self.ddb.commits, 1)

    def test_stored_but_not_emitted_reemits_the_stored_decision(self):
        e = event_dict(FLEX)
        self.run_batch([sqs_record(json.dumps(e))])
        item = self.idem(e["event_id"])
        stored = json.loads(item["record"]["S"])
        stored["refund_rule_id"] = "R-FLEX"
        stored["marker"] = "stored-not-recomputed"
        item["record"]["S"] = json.dumps(stored)
        item["emitted"]["BOOL"] = False                               # as if the Lambda died between 5f and 5h
        self.run_batch([sqs_record(json.dumps(e), mid="m-02", receive=2)])
        self.assertEqual(self.fh.records[-1].get("marker"), "stored-not-recomputed")
        self.assertEqual(len(self.msgs("refund.reemitted")), 1)
        self.assertTrue(self.idem(e["event_id"])["emitted"]["BOOL"])

    def test_same_event_id_with_a_different_payload_is_a_conflict(self):
        e = event_dict(FLEX)
        self.run_batch([sqs_record(json.dumps(e))])
        changed = dict(e, fare_amount="1.00")
        self.run_batch([sqs_record(json.dumps(changed), mid="m-02")])
        conf = self.msgs("refund.conflict")
        self.assertEqual(len(conf), 1)
        self.assertEqual(conf[0]["level"], "WARNING")
        self.assertEqual(self.fh.records[-1]["refund_rule_id"], "R-CONFLICT")
        self.assertNotEqual(self.fh.records[-1]["decision_id"], e["event_id"])
        self.assertEqual(self.ticket(FLEX)["version"]["N"], "1", "a conflict never moves the ticket")

    # ---------- the state machine through the handler ----------
    def test_late_older_event_is_stale_and_leaves_the_ticket(self):
        self.run_batch([sqs_record(event_body(FLEX, n=3), mid="m-03")])
        self.run_batch([sqs_record(event_body(FLEX, n=2), mid="m-02")])   # Day 6's late 02
        self.assertEqual([d["refund_rule_id"] for d in self.msgs("refund.decided")], ["R-FLEX", "R-STALE"])
        self.assertEqual(self.ticket(FLEX)["version"]["N"], "1")
        self.assertEqual(self.ticket(FLEX)["last_event_id"]["S"], event_dict(FLEX, n=3)["event_id"])

    def test_a_newer_second_cancellation_after_a_refund_is_rejected(self):
        self.run_batch([sqs_record(event_body(SAVER, n=1), mid="m-01")])
        self.run_batch([sqs_record(event_body(SAVER, n=2), mid="m-02")])
        self.assertEqual([d["refund_rule_id"] for d in self.msgs("refund.decided")], ["R-SAVER", "R-DUPREFUND"])
        self.assertEqual(self.ticket(SAVER)["version"]["N"], "2")

    # ---------- 5c: bad data ----------
    def test_schema_invalid_event_is_quarantined_and_rejected(self):
        bad = event_dict(FLEX)
        bad["fare_amount"] = 8450.0
        out = self.run_batch([sqs_record(json.dumps(bad))])
        self.assertEqual(out, {"batchItemFailures": []}, "bad data is decided, not retried")
        self.assertIn(f"quarantine/schema/{bad['event_id']}.json", self.s3.objects)
        self.assertEqual(self.fh.records[0]["refund_rule_id"], "R-INVALID")
        self.assertIsNone(self.ticket(FLEX))

    def test_not_json_is_rejected_without_a_decision(self):
        out = self.run_batch([sqs_record("not json")])
        self.assertEqual(out, {"batchItemFailures": []})
        self.assertEqual(self.msgs("event.rejected")[0]["error_code"], "not_json")
        self.assertEqual(self.fh.records, [])

    # ---------- retries and the dead-letter trail ----------
    def test_missing_booking_is_retried_with_every_trail_field(self):
        out = self.run_batch([sqs_record(event_body(FLEX, ticket_number=MISSING), receive=2, cid="trail-01")])
        self.assertEqual(self.failed(out), ["m-01"])
        r = self.msgs("event.retrying")
        self.assertEqual(len(r), 1)
        line = r[0]
        self.assertEqual(line["level"], "ERROR")
        for k, v in {"correlation_id": "trail-01", "message_id": "m-01", "attempt": 2, "error_type": "BookingNotFound",
                     "error_code": "booking_not_found", "boundary": "sqs(refund_events)->lambda(refund_decider)",
                     "code_version": "abc1234", "ticket_number": MISSING}.items():
            self.assertEqual(line.get(k), v, k)

    def test_the_attempt_that_equals_max_receive_logs_dead_lettering(self):
        self.run_batch([sqs_record(event_body(FLEX, ticket_number=MISSING), receive=5)])
        self.assertEqual(len(self.msgs("event.dead_lettering")), 1)
        self.assertEqual(self.msgs("event.retrying"), [])

    def test_unsupported_version_is_retried(self):
        out = self.run_batch([sqs_record(event_body(FLEX, version="1.1"))])
        self.assertEqual(self.failed(out), ["m-01"])
        self.assertEqual(self.msgs("event.retrying")[0]["error_code"], "version")

    def test_commit_conflict_rereads_and_then_succeeds(self):
        self.ddb.fail_commits = 1
        out = self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(out, {"batchItemFailures": []})
        self.assertEqual(len(self.msgs("refund.decided")), 1)
        self.assertEqual(len(self.fh.records), 1)

    def test_three_commit_conflicts_raise(self):
        self.ddb.fail_commits = 3
        out = self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(self.failed(out), ["m-01"])
        self.assertEqual(self.msgs("event.retrying")[0]["error_code"], "commit_conflict")
        self.assertEqual(self.fh.records, [])

    # ---------- batches ----------
    def test_a_poison_record_holds_back_its_own_pnr_only(self):
        a1 = event_dict(FLEX, n=1, ticket_number=MISSING)
        a2 = event_dict(FLEX, n=2)
        recs = [sqs_record(json.dumps(a1), mid="m-a1"), sqs_record(json.dumps(a2), mid="m-a2"),
                sqs_record(event_body(SAVER), mid="m-b1")]
        out = self.run_batch(recs)
        self.assertEqual(self.failed(out), ["m-a1", "m-a2"])
        self.assertEqual([d["ticket_number"] for d in self.msgs("refund.decided")], [SAVER])

    def test_archive_first_and_a_failed_archive_decides_nothing(self):
        self.fh.fail_always = True
        with self.assertRaises(Exception):
            self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(self.msgs("refund.decided"), [])
        self.assertEqual(self.ddb.commits, 0)

    # ---------- the contract ----------
    def test_every_line_conforms_to_v1_3_and_carries_code_version(self):
        recs = [sqs_record(event_body(FLEX, n=1), mid="m-01"), sqs_record("not json", mid="m-02", group="ZZZZZZ"),
                sqs_record(event_body(SAVER, ticket_number=MISSING), mid="m-03", cid=None),
                sqs_record(event_body(BIG), mid="m-04")]
        self.run_batch(recs)
        self.run_batch([sqs_record(event_body(FLEX, n=1), mid="m-05")])
        self.assertTrue(all(x.get("code_version") == "abc1234" for x in self.lines()))
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False) as f:
            f.write("\n".join(CAP.lines) + "\n")
        pii = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        json.dump({"Records": [{"body": event_body(FLEX)}, {"body": event_body(BIG)}]}, pii)   # values a log must never hold
        pii.close()
        r = subprocess.run([sys.executable, str(CHECKER), f.name, "--pii", pii.name], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-800:])
        self.assertIn("v1.3", r.stdout)
        self.assertTrue(self.msgs("inference.scored"), "the FLEX approval was scored: its line was checked too")

    # ---------- Module 8: step 5e asks the model ----------
    def inference_lines(self):
        return [x for x in self.lines() if x["message"].startswith("inference.")]

    def test_an_approve_is_scored_once_logged_with_its_metric_and_archived(self):
        self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(len(self.sm.calls), 1)
        self.assertEqual(self.sm.calls[0]["endpoint"], "accelya-m8-test-refund-risk")
        [line] = self.msgs("inference.scored")
        self.assertEqual((line["level"], line["recommendation"], line["model_version"]), ("INFO", "auto_approve", "refund-risk-v1"))
        self.assertIsInstance(line["inference_ms"], (int, float))
        self.assertEqual(line["recommendation_count"], 1)
        cwm = line["_aws"]["CloudWatchMetrics"][0]
        self.assertEqual(cwm["Namespace"], "Accelya/Refunds")
        self.assertEqual(cwm["Dimensions"], [["recommendation"], ["model_version", "recommendation"]])
        [inf] = self.fh.inference
        self.assertEqual(set(inf["features"]), FEATURES)
        self.assertEqual((inf["event_id"], inf["recommendation"], inf["model_version"]),
                         (event_dict(FLEX)["event_id"], "auto_approve", "refund-risk-v1"))
        rec = self.fh.records[0]
        self.assertEqual((rec["decision"], rec["refund_rule_id"]), ("APPROVE", "R-FLEX"))
        self.assertEqual(rec["risk"]["recommendation"], "auto_approve")
        self.assertEqual(rec["pins"]["model_version"], "refund-risk-v1")
        self.assertEqual(self.msgs("refund.decided")[0]["recommendation"], "auto_approve")

    def test_the_endpoint_receives_the_four_features_and_nothing_else(self):
        self.run_batch([sqs_record(event_body(FLEX))])
        body = self.sm.calls[0]["body"]
        self.assertEqual(set(body), {"features"})
        self.assertEqual(set(body["features"]), FEATURES)
        self.assertNotIn("Ananya", json.dumps(body))

    def test_a_medium_score_holds_the_refund_for_review(self):
        self.sm.score = 0.5
        self.run_batch([sqs_record(event_body(FLEX))])
        rec = self.fh.records[0]
        self.assertEqual((rec["decision"], rec["refund_rule_id"]), ("MANUAL_REVIEW", "R-RISK"))
        self.assertEqual(rec["refund_amount"], event_dict(FLEX)["fare_amount"], "the proposed amount stays for the reviewer")
        self.assertEqual(self.ticket(FLEX)["state"]["S"], "REVIEW")
        self.assertEqual(self.sns.published[0]["attributes"]["decision"]["StringValue"], "MANUAL_REVIEW")

    def test_a_high_score_is_r_riskhigh_and_never_a_reject(self):
        self.sm.score = 0.93
        self.run_batch([sqs_record(event_body(FLEX))])
        rec = self.fh.records[0]
        self.assertEqual((rec["decision"], rec["refund_rule_id"]), ("MANUAL_REVIEW", "R-RISKHIGH"))
        self.assertEqual(self.msgs("inference.scored")[0]["recommendation"], "reject_suggested")
        self.assertEqual(self.ticket(FLEX)["state"]["S"], "REVIEW", "the hold moves the ticket in the same transaction")

    def test_a_broken_score_is_never_put_in_a_band(self):
        for i, (bad, fc) in enumerate(((-0.2, "Y"), (1.7, "B"), (float("nan"), "M"))):
            self.sm.score = bad
            self.run_batch([sqs_record(json.dumps(event_dict(ticket_of(fc, below=20000), n=i + 1)), mid=f"m-{i}")])
        self.assertEqual([x["error_code"] for x in self.msgs("inference.failed")], ["bad_response"] * 3)
        self.assertEqual([r["refund_rule_id"] for r in self.fh.records], ["R-NOMODEL"] * 3)

    def test_a_commit_conflict_reuses_the_score_one_call_per_record(self):
        self.ddb.fail_commits = 1
        self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(len(self.sm.calls), 1, "the retry round the loop reuses the first assessment")
        self.assertEqual(len(self.msgs("inference.scored")), 1)
        self.assertEqual(len(self.fh.inference), 1)
        self.assertEqual(self.fh.records[0]["refund_rule_id"], "R-FLEX")

    def test_too_little_time_to_commit_gives_the_record_back(self):
        ctx = FakeContext()
        ctx.remaining = 3000                         # < 5 s: not even a fallback can be committed
        out = fn.handler({"Records": [sqs_record(event_body(FLEX))]}, ctx)
        self.assertEqual(self.failed(out), ["m-01"], "back to SQS: retried later, FIFO order kept")
        self.assertEqual((self.sm.calls, self.fh.records), ([], []))
        self.assertEqual(self.msgs("event.retrying")[0]["error_code"], "out_of_time")

    def test_near_the_deadline_the_model_is_not_called(self):
        ctx = FakeContext()
        ctx.remaining = 7000                         # < 1 s + 2 s + 5 s reserve
        fn.handler({"Records": [sqs_record(event_body(FLEX))]}, ctx)
        self.assertEqual(self.sm.calls, [])
        self.assertEqual(self.msgs("inference.failed")[0]["error_code"], "deadline")
        self.assertEqual(self.fh.records[0]["refund_rule_id"], "R-NOMODEL")

    def test_a_timeout_falls_back_to_manual_review_without_a_retry(self):
        self.sm.error = ReadTimeoutError(endpoint_url="https://runtime.sagemaker")
        out = self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(out, {"batchItemFailures": []}, "a missing model is decided (R-NOMODEL), not retried")
        self.assertEqual(len(self.sm.calls), 1, "no retry inside the budget")
        [line] = self.msgs("inference.failed")
        self.assertEqual((line["level"], line["recommendation"], line["error_code"], line["error_type"]),
                         ("WARNING", "no_model", "timeout", "ReadTimeoutError"))
        self.assertEqual(line["model_version"], "refund-risk-v1")
        self.assertEqual(self.fh.records[0]["refund_rule_id"], "R-NOMODEL")
        self.assertEqual(self.fh.inference[0]["error_code"], "timeout")
        self.assertIsNone(self.fh.inference[0]["score"])

    def test_throttling_and_a_wrong_model_version_are_no_model_too(self):
        self.sm.error = ClientError({"Error": {"Code": "ThrottlingException", "Message": "Rate exceeded"}}, "InvokeEndpoint")
        self.run_batch([sqs_record(event_body(FLEX))])
        self.sm.error, self.sm.version = None, "refund-risk-v2"
        self.run_batch([sqs_record(event_body(SAVER))])
        self.assertEqual([x["error_code"] for x in self.msgs("inference.failed")], ["throttled", "version_mismatch"])
        self.assertEqual([r["refund_rule_id"] for r in self.fh.records], ["R-NOMODEL", "R-NOMODEL"])

    def test_no_endpoint_yet_means_no_call_and_no_model(self):
        fn.scorer = Scorer(self.sm, "", "none")
        self.run_batch([sqs_record(event_body(FLEX))])
        self.assertEqual(self.sm.calls, [])
        self.assertEqual(self.msgs("inference.failed")[0]["error_code"], "not_deployed")
        self.assertEqual(self.fh.records[0]["refund_rule_id"], "R-NOMODEL")

    def test_only_an_approve_calls_the_model(self):
        noshow = event_dict(SAVER, no_show_flag=True)
        bad = event_dict(ticket_of("M"))
        bad["fare_amount"] = 100.0
        self.run_batch([sqs_record(event_body(BIG), mid="m-01"), sqs_record(json.dumps(noshow), mid="m-02"),
                        sqs_record(json.dumps(bad), mid="m-03")])
        self.assertEqual([d["refund_rule_id"] for d in self.msgs("refund.decided")], ["R-HIGHVALUE", "R-NOSHOW", "R-INVALID"])
        self.assertEqual(self.sm.calls, [], "rules-only decisions cost no model call")
        self.assertEqual(self.inference_lines(), [])

    def test_a_replay_never_calls_the_model_again(self):
        body = event_body(FLEX)
        self.run_batch([sqs_record(body, mid="m-01")])
        self.run_batch([sqs_record(body, mid="m-02")])
        self.assertEqual(len(self.sm.calls), 1, "the stored decision is replayed, never re-scored")
        self.assertEqual(len(self.msgs("inference.scored")), 1)

    def test_features_scores_and_amounts_never_reach_logs_or_notifications(self):
        self.sm.score = 0.5
        self.run_batch([sqs_record(event_body(FLEX))])
        logs, notes = "\n".join(CAP.lines), json.dumps(self.sns.published)
        for k in FEATURES | {"score", "risk_score", "features"}:
            self.assertNotIn(f'"{k}"', logs, k)
            self.assertNotIn(f'"{k}"', notes, k)
        self.assertNotIn(event_dict(FLEX)["fare_amount"], logs)


class ContractV13Tests(unittest.TestCase):
    """The checker (day2/scripts/check_logs.py) enforces contract v1.3 on EMF lines: your emf.py must pass it."""
    def line(self, **over):
        import emf
        base = {"ts": "2026-12-02T05:00:00.000Z", "level": "INFO", "service": "accelya-m8-test-refund-decider",
                "correlation_id": "test-d8-001", "boundary": "sqs(refund_events)->lambda(refund_decider)",
                "message": "inference.scored", "event_id": "evt-ABC123-01",
                **emf.metric_fields("auto_approve", "refund-risk-v1", 12.34, "Accelya/Refunds", 1796000000000)}
        base.update(over)
        return base

    def check(self, obj):
        return check_logs.check_line(obj, json.dumps(obj))

    def test_emf_line_from_metric_fields_is_conformant(self):
        self.assertEqual(self.check(self.line()), [])
        self.assertEqual(self.line()["inference_ms"], 12.3)

    def test_a_pnr_dimension_is_rejected(self):
        obj = self.line(pnr="ABC123")
        obj["_aws"] = copy.deepcopy(obj["_aws"])
        obj["_aws"]["CloudWatchMetrics"][0]["Dimensions"] = [["recommendation"], ["pnr"]]
        self.assertTrue(any("dimension 'pnr' is not allowed" in v for v in self.check(obj)), self.check(obj))

    def test_inference_line_without_model_version_is_rejected(self):
        obj = self.line()
        del obj["model_version"]
        obj["_aws"]["CloudWatchMetrics"][0]["Dimensions"] = [["recommendation"]]
        self.assertIn("'inference.scored' record without 'model_version'", self.check(obj))


if __name__ == "__main__":
    unittest.main()
