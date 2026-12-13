#!/usr/bin/env python3
"""Offline self-checks for capstone_flow.py and replay.py (no AWS):  python3 day10/capstone/test_capstone.py"""
import gzip
import hashlib
import json
import re
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import capstone_flow as cf  # noqa: E402
import replay as rp  # noqa: E402
import audit as au  # noqa: E402
import drill as dr  # noqa: E402

RUN = "rohitb-d10-001"
DAY, TS = "2026-12-11", "2026-12-11T09:00:00Z"
CID_OK = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
EVENT_ID_OK = re.compile(r"^[A-Za-z0-9-]{1,40}$")


def built():
    dref, vrules = cf.ref_data.load_ref(cf.DREF), cf.validator.load_rules(cf.RULES)
    return cf.build_state(RUN, DAY, TS, cf.traffic.BOOKINGS, set(), dref, vrules), dref, vrules


class FlowChecks(unittest.TestCase):
    def test_pick_mix_and_exclusions(self):
        (st, data), dref, vrules = built()
        self.assertEqual(sorted(st["classes"].values()), ["high", "other", "other", "other", "other", "saver"])
        self.assertEqual(len(set(st["events"])), 6)                       # distinct PNRs
        used = {st["tickets"][0]}
        pnr = cf.traffic.BOOKINGS[st["tickets"][0]]["pnr"]
        again = cf.pick(RUN, cf.traffic.BOOKINGS, used, dref, vrules, DAY, TS)
        self.assertNotIn(pnr, {cf.traffic.BOOKINGS[t]["pnr"] for t, _ in again})   # used ticket AND its PNR are out
        self.assertEqual(cf.pick(RUN, cf.traffic.BOOKINGS, set(), dref, vrules, DAY, TS),
                         cf.pick(RUN, cf.traffic.BOOKINGS, set(), dref, vrules, DAY, TS))   # deterministic

    def test_csv_precheck_and_agency(self):
        (st, data), _, vrules = built()
        n, bad = cf.precheck(st["file"], data, vrules)
        self.assertEqual((n, bad), (6, []))
        broken = data.replace(b"24924614", b"1234")                       # R-09 needs 8 digits
        self.assertTrue(cf.precheck(st["file"], broken, vrules)[1])

    def test_events_schema_ids_and_no_pii(self):
        (st, _), _, _ = built()
        validate = cf.contract.load_validator(cf.SCHEMA)
        for pnr, ev in st["events"].items():
            self.assertIsNone(cf.contract.validate(json.dumps(ev), validate)[1])
            self.assertNotIn("passenger_name", ev)
            self.assertNotIn("contact_email", ev)
            self.assertTrue(EVENT_ID_OK.match(ev["event_id"]))
            self.assertTrue(CID_OK.match(f"{RUN}-{pnr}"))
            self.assertEqual(ev["cancellation_timestamp"], TS)

    def test_id_lengths_at_the_limit(self):
        run = "abcdefghijklm-d10-001"                                      # keep a 29-char run in mind
        longest = "a" * 21 + "-d10-001"
        self.assertEqual(len(longest), 29)
        self.assertLessEqual(len(f"evt-{longest}-ABCDEF"), 40)
        self.assertLessEqual(len(f"rp-{longest}-rp99-evt-{longest}-ABCDEF"), 128)
        with self.assertRaises(cf.Stop):
            cf.check_run("a" * 22 + "-d10-001")
        with self.assertRaises(cf.Stop):
            cf.check_run("rohitb-d10-1")
        cf.check_run(run)

    def test_manifest_gate(self):
        ok = {"source_sha256": "x", "file_route": "accepted", "balanced": True, "rows_in": 6, "validated": 5,
              "flagged": 1, "duplicates": 0, "quarantined": {}}
        self.assertEqual(cf.manifest_problems(ok, "x", 6), [])
        for k, v in (("file_route", "quarantine"), ("balanced", False), ("rows_in", 5), ("duplicates", 1),
                     ("quarantined", {"schema": 1}), ("validated", 4)):
            self.assertTrue(cf.manifest_problems({**ok, k: v}, "x", 6), k)
        self.assertTrue(cf.manifest_problems(ok, "y", 6))

    def test_curated_gate_and_settlement_date(self):
        self.assertEqual(cf.settlement_date("2026-12-11"), "2026-12-18")  # Friday -> next Friday
        m = {"correlation_id": f"{RUN}-job", "balanced": True, "partitions": {"settlement_date=2026-12-18/airline_code=AI": 6}}
        self.assertEqual(cf.curated_problems(m, RUN, "2026-12-18"), [])
        self.assertEqual(len(cf.curated_problems({**m, "correlation_id": "other-job"}, RUN, "2026-12-18")), 1)
        self.assertEqual(len(cf.curated_problems({**m, "partitions": {}}, RUN, "2026-12-18")), 1)

    def test_post_retry_policy(self):
        calls = []
        def make(codes):
            it = iter(codes)
            return lambda *a: (calls.append(a[3]), next(it))[1]
        for codes, want in (([200], (200, 1)), ([None, 500, 200], (200, 3)), ([429, 200], (200, 2)),
                            ([400], (400, 1)), ([403], (403, 1)), ([500, 500, 503], (503, 3))):
            calls.clear()
            self.assertEqual(cf.post_with_retry("u", "k", "c", b"{}", post=make(codes), sleep=lambda s: None), want)
            self.assertEqual(set(calls), {b"{}"})                          # always the same bytes


def archive_line(mid, cid, body, ts="1700000000000"):
    return json.dumps({"message_id": mid, "correlation_id": cid, "sent_timestamp": ts, "message_group_id": "G",
                       "body": body}, separators=(",", ":"))


class ReplayChecks(unittest.TestCase):
    def setUp(self):
        (self.st, _), _, _ = built()
        self.pnr, self.ev = sorted(self.st["events"].items())[0]
        self.body = json.dumps(self.ev)                                   # an archive keeps the raw body string

    def lines(self):
        return [archive_line("m1", f"{RUN}-{self.pnr}", self.body, "100"),
                archive_line("m2", f"{RUN}-{self.pnr}", self.body, "200"),              # re-archived SQS retry
                archive_line("m3", f"{RUN}-rp1-{self.pnr}", self.body, "300"),          # a replay: not an original
                archive_line("m4", f"{RUN}-0010-{self.pnr}", self.body, "100"),         # another run's prefix
                archive_line("m5", "m8-abcdef", self.body, "100")]                      # minted id: not mine

    def test_original_vs_replay_regex(self):
        self.assertTrue(rp.is_original(RUN, f"{RUN}-ABC123"))
        self.assertFalse(rp.is_original(RUN, f"{RUN}-rp1-ABC123"))
        self.assertTrue(rp.is_replay(RUN, f"{RUN}-rp12-ABC123"))
        self.assertFalse(rp.is_replay(RUN, f"{RUN}-ABC123"))
        self.assertFalse(rp.is_original(RUN, f"{RUN}-0010-ABC123"))

    def test_originals_dedupe_keeps_earliest_body_verbatim(self):
        out = rp.originals(RUN, self.lines())
        self.assertEqual(list(out), [self.ev["event_id"]])
        self.assertEqual(out[self.ev["event_id"]]["body"], self.body)
        self.assertEqual(out[self.ev["event_id"]]["message_id"], "m1")

    def test_two_bodies_for_one_event_stop(self):
        other = json.dumps({**self.ev, "fare_amount": "1.00"})
        with self.assertRaises(rp.Refused):
            rp.originals(RUN, [archive_line("a", f"{RUN}-{self.pnr}", self.body), archive_line("b", f"{RUN}-{self.pnr}", other)])

    def test_bad_line_aborts(self):
        with self.assertRaises(rp.Refused):
            rp.originals(RUN, ["{not json"])

    def test_sort_order(self):
        evs = [{"pnr": "B", "cancellation_timestamp": "2", "event_id": "e2"}, {"pnr": "A", "cancellation_timestamp": "3", "event_id": "e3"},
               {"pnr": "A", "cancellation_timestamp": "1", "event_id": "e1"}]
        self.assertEqual([e["event_id"] for e in rp.sort_events(evs)], ["e1", "e3", "e2"])

    def test_send_params(self):
        p = rp.send_params("rohitb-d10-001-rp3", self.ev["event_id"], self.ev["pnr"], self.body)
        self.assertEqual(p["MessageGroupId"], self.pnr)
        self.assertEqual(p["MessageDeduplicationId"], f"rp-{RUN}-rp3-{self.ev['event_id']}")
        self.assertEqual(p["MessageBody"], self.body)
        self.assertEqual(p["MessageAttributes"]["correlation_id"]["StringValue"], f"{RUN}-rp3-{self.pnr}")
        self.assertTrue(CID_OK.match(p["MessageAttributes"]["correlation_id"]["StringValue"]))
        self.assertLessEqual(len(p["MessageDeduplicationId"]), 128)

    def test_g4_hash_matches_decider_formula(self):
        self.assertEqual(rp.payload_sha256(json.loads(self.body)), hashlib.sha256(
            json.dumps(self.ev, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        src = (cf.ROOT / "day8/src/decider/handler.py").read_text()          # the decider's formula, line for line
        self.assertIn('json.dumps(event, sort_keys=True, separators=(",", ":")).encode()', src)

    def test_fingerprint_is_canonical_and_sensitive(self):
        a = {"event_id": {"S": "e"}, "emitted": {"BOOL": True}, "expires_at": {"N": "1"}}
        b = {"expires_at": {"N": "1"}, "emitted": {"BOOL": True}, "event_id": {"S": "e"}}
        self.assertEqual(rp.item_digest(a), rp.item_digest(b))
        self.assertNotEqual(rp.item_digest(a), rp.item_digest({**a, "emitted": {"BOOL": False}}))
        self.assertEqual(rp.item_digest(None), "ABSENT")

    def test_diff_and_verdict(self):
        before = {"idem": {"e": "h1"}, "tickets": {"t": "h2"}, "decisions": ["k1"], "errors": []}
        self.assertEqual(rp.diff(before, dict(before)), [])
        after = {**before, "tickets": {"t": "h3"}, "decisions": ["k1", "k2"]}
        self.assertEqual(len(rp.diff(before, after)), 2)
        counted = {**before, "counts": {"idem": 6, "tickets": 6}}
        self.assertEqual(rp.diff(counted, {**counted, "counts": {"idem": 7, "tickets": 6}}), ["count:idem"])
        outcomes = {"e": {"refund.duplicate_skipped": 1}}
        self.assertEqual(rp.verdict(["e"], outcomes, []), "UNCHANGED")
        self.assertEqual(rp.verdict(["e"], outcomes, ["x"]), "CHANGED")
        self.assertEqual(rp.verdict(["e", "f"], outcomes, []), "INCOMPLETE")
        self.assertEqual(rp.verdict(["e"], {"e": {"refund.conflict": 1}}, []), "CHANGED")
        self.assertEqual(rp.verdict(["e"], {"e": {"refund.duplicate_skipped": 2}}, []), "CHANGED")

    def test_gzip_roundtrip_reader(self):
        raw = gzip.compress(("\n".join(self.lines()) + "\n").encode())
        self.assertEqual(len(rp.parse_lines(raw)), 5)


class BonusChecks(unittest.TestCase):
    """B1 audit and B2 drills: the pure parts."""
    def setUp(self):
        (self.st, _), self.ref, _ = built()

    def record_for(self, pnr, score=0.1):
        ev = self.st["events"][pnr]
        d = cf.decider.decide(ev, dict(cf.FRESH_TICKET), self.ref.booking(ev["ticket_number"]), self.ref)
        rec = {"decision_id": ev["event_id"], "event_id": ev["event_id"], "decision": d.decision,
               "refund_rule_id": d.refund_rule_id, "refund_amount": d.refund_amount,
               "pins": {"rules_sha256": self.ref.rules_sha256, "ref_data_sha256": self.ref.ref_data_sha256}}
        if au.risk.should_score(d):
            rc = au.risk.recommend(score, self.ref.policy["risk_bands"])
            rec["risk"] = {"recommendation": rc, "score": score}
            d2 = au.risk.apply(d, rc)
            rec.update(decision=d2.decision, refund_rule_id=d2.refund_rule_id)
        return ev, rec

    def test_audit_match_every_class(self):
        for pnr in self.st["events"]:
            for score in (0.1, 0.5, 0.9):
                ev, rec = self.record_for(pnr, score)
                self.assertEqual(au.audit_one(ev, rec, self.ref)[0], "MATCH", (pnr, score))

    def test_audit_catches_tampering(self):
        pnr = next(p for p, k in self.st["classes"].items() if k == "saver")
        ev, rec = self.record_for(pnr)
        self.assertEqual(au.audit_one(ev, {**rec, "refund_amount": "1.00"}, self.ref)[0], "MISMATCH")
        self.assertEqual(au.audit_one(ev, {**rec, "pins": {"rules_sha256": "x"}}, self.ref)[0], "PIN_DRIFT")
        self.assertEqual(au.audit_one(ev, {k: v for k, v in rec.items() if k != "risk"}, self.ref)[0], "MISMATCH")
        self.assertEqual(au.audit_one(ev, {**rec, "risk": {"recommendation": "auto_approve", "score": 0.9}}, self.ref)[0], "MISMATCH")
        self.assertEqual(au.audit_one(ev, None, self.ref)[0], "NO_RECORD")
        high = next(p for p, k in self.st["classes"].items() if k == "high")
        ev, rec = self.record_for(high)
        self.assertEqual(au.audit_one(ev, {**rec, "risk": {"recommendation": "auto_approve", "score": 0.1}}, self.ref)[0], "MISMATCH")

    def test_conflict_drill_body(self):
        pnr, ev = dr.conflict_body(self.st)
        orig = self.st["events"][pnr]
        self.assertNotEqual(self.st["classes"][pnr], "high")
        self.assertEqual(ev["event_id"], orig["event_id"])                         # same id ...
        self.assertNotEqual(rp.payload_sha256(ev), rp.payload_sha256(orig))       # ... different hash: R-CONFLICT
        self.assertEqual(orig["cancellation_timestamp"], TS)                      # the frozen state is untouched
        high = next(p for p, k in self.st["classes"].items() if k == "high")
        with self.assertRaises(SystemExit):
            dr.conflict_body(self.st, high)

    def test_poison_drill_body(self):
        pnr, ev = dr.poison_body(self.st, 1)
        self.assertNotIn(ev["ticket_number"], cf.traffic.BOOKINGS)               # BookingNotFound -> retries -> DLQ
        self.assertIsNone(cf.contract.validate(json.dumps(ev), cf.contract.load_validator(cf.SCHEMA))[1])
        cid = f"{RUN}-dl1-{pnr}"
        self.assertTrue(CID_OK.match(cid))
        self.assertFalse(rp.is_original(RUN, cid) or rp.is_replay(RUN, cid))
        self.assertFalse(re.fullmatch(rf"evt-{RUN}-[A-Z0-9]{{6}}", ev["event_id"]))   # outside the SQL's run scope
        self.assertFalse(rp.is_original(RUN, f"{RUN}-dr1-ABC123") or rp.is_replay(RUN, f"{RUN}-dr1-ABC123"))


if __name__ == "__main__":
    unittest.main(verbosity=1)
