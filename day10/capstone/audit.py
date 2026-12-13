#!/usr/bin/env python3
"""Bonus B1: decision audit. Re-derive every decision of a run, independently, from the archive and the pinned rules.

    source day10/scripts/env.sh $L
    python3 day10/capstone/audit.py --run $L-d10-001

Why: every decision record carries pins (rules_sha256, ref_data_sha256, code_version, model_version) so that "a replay
(Module 10) can prove it would decide the same way" (day8/src/decider/ref_data.py docstring). The replay proves the
STORED decision is kept; this proves the stored decision was RIGHT: same event (from archive/), same pinned rules
(checked by hash), same pure decide(), same risk mapping for the recorded model score -> same decision, rule and amount.
Reads S3 only (archive/, decisions/). No writes, no queue, no model call.

Per event: MATCH | MISMATCH (what differs) | PIN_DRIFT (the record was made with other rules or reference data) |
NO_RECORD (no terminal decision yet) | NOT_FRESH (ticket was not new: decide() needs its prior state, out of scope).
Exit: 0 all MATCH | 1 AWS error | 2 arguments/environment | 4 anything else.
"""
import argparse
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "day8" / "src" / "decider"))

import decide as decider  # noqa: E402
import ref_data  # noqa: E402
import risk  # noqa: E402
import replay  # noqa: E402  (archive reader, S3 listing, line parser)

FRESH = {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}


def audit_one(event, record, ref, used_before=False):
    """Pure. event = the archived body (parsed); record = the terminal decision record (or None)."""
    if record is None:
        return "NO_RECORD", "no terminal decision in decisions/"
    if used_before:
        return "NOT_FRESH", "ticket had earlier events: prior state needed"
    pins = record.get("pins", {})
    if (pins.get("rules_sha256"), pins.get("ref_data_sha256")) != (ref.rules_sha256, ref.ref_data_sha256):
        return "PIN_DRIFT", "record made with other rules or reference data than this checkout"
    d = decider.decide(event, dict(FRESH), ref.booking(event["ticket_number"]), ref)
    block = record.get("risk")
    if risk.should_score(d):
        if block is None:
            return "MISMATCH", "an APPROVE that was never scored"
        rec_class = block.get("recommendation")
        if block.get("score") is not None and risk.recommend(block["score"], ref.policy["risk_bands"]) != rec_class:
            return "MISMATCH", "recorded score maps to another recommendation"
        d = risk.apply(d, rec_class)
    elif block is not None:
        return "MISMATCH", "scored, but decide() did not APPROVE"
    want = (d.decision, d.refund_rule_id, d.refund_amount)
    got = (record.get("decision"), record.get("refund_rule_id"), record.get("refund_amount"))
    if want != got:
        return "MISMATCH", f"re-derived {want}, recorded {got}"
    return "MATCH", f"{d.decision} {d.refund_rule_id}" + (f" (model: {block['recommendation']})" if block else "")


def terminal_records(s3, event_ids, days):
    out = {}
    for d in days:
        for k in replay.list_keys(s3, f"decisions/ingest_dt={d}/"):
            for rec in replay.parse_lines(s3.get_object(Bucket=os.environ["B"], Key=k.split("|")[0])["Body"].read()):
                if rec.get("decision_id") in event_ids and rec.get("decision_id") == rec.get("event_id"):
                    out[rec["decision_id"]] = rec          # re-emits are identical copies: last one wins, same content
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    a = ap.parse_args(argv)
    if not replay.RUN_RE.match(a.run):
        print("run id must look like <id>-d10-NNN")
        return 2
    replay.need_env("B")
    import boto3
    from botocore.exceptions import BotoCoreError, ClientError
    ref = ref_data.load_ref(ROOT / "day8" / "src" / "decider" / "ref")
    try:
        s3, days = boto3.client("s3"), replay.last_days()
        found = replay.read_archive(s3, a.run, days)
        records = terminal_records(s3, set(found), days)
    except replay.Refused as e:
        print(f"REFUSED: {e}")
        return 4
    except (ClientError, BotoCoreError) as e:
        print(f"AWS error: {type(e).__name__}")
        return 1
    results = {}
    for eid, row in sorted(found.items(), key=lambda kv: kv[1]["event"]["pnr"]):
        status, why = audit_one(row["event"], records.get(eid), ref)
        results[eid] = status
        print(f"  {row['event']['pnr']}  {status:<9} {why}")
    n = sum(1 for s in results.values() if s == "MATCH")
    print(f"audit {a.run}: {n}/{len(results)} decisions re-derived from archive + pinned rules "
          f"(rules {ref.rules_sha256[:12]}, ref data {ref.ref_data_sha256[:12]})")
    return 0 if results and n == len(results) else 4


if __name__ == "__main__":
    sys.exit(main())
