#!/usr/bin/env python3
"""Bonus B2: fault drills. Attack our own run through the front door and show every safety net catch it.

    source day10/scripts/env.sh $L
    python3 day10/capstone/drill.py --run $L-d10-001 --conflict     # tampered resend of one event: R-CONFLICT
    python3 day10/capstone/drill.py --run $L-d10-001 --poison       # unknown ticket: 5 receives -> DLQ -> alarm
    python3 day10/capstone/drill.py --run $L-d10-001 --conflict --dry-run   # print what would be sent, send nothing
    python3 day10/capstone/drill.py --run $L-d10-001 --dispose        # find the poison message in the DLQ by id (read-only)
    python3 day10/capstone/drill.py --run $L-d10-001 --dispose --yes  # ...and delete that ONE verified message

RUN THEM ONLY AFTER replay.py has printed its verdict: both drills add to decisions/, the archive or the DLQ, and the
replay's gates and fingerprints would then (rightly) refuse or say CHANGED.

conflict  The frozen body of ONE event of the run (default: the first SAVER/other PNR, never the high-value one), with
          cancellation_timestamp + 1 s: same event_id, different payload_sha256. POSTed through the API (a sender that
          "corrects" an event without a new id). Expect: decider refund.conflict WARNING; a decision record
          <event_id>-conflict-<sha8> (MANUAL_REVIEW R-CONFLICT, 0.00) also sent to the review inbox; idempotency and
          ticket state unchanged. Then: 11 shows the event OK with conflicts 1, 12 still 0 rows, 15 an H3_CONFLICT row,
          audit.py still MATCH. The money did not move: that is the point.
poison    A cancellation for ticket 098-0000000000 (in no booking record), pnr DRILL<k>, event_id drl-<run>-<k>,
          correlation <run>-dl<k>-DRILL<k>. The decider raises BookingNotFound (retryable: the PSS sync may be late),
          SQS redelivers every 180 s, attempt 5 logs event.dead_lettering and the message moves to the DLQ (about
          12-15 min). The alarm accelya-m8-<id>-dlq-not-empty goes to the ops inbox. Its own PNR is its own FIFO group,
          so no run event is held back. None of the run's queries see it (other event id, no curated ticket).
          Disposition after the evidence: peek it by correlation id (plan O1), then delete that one message (asked first).

Correlation ids <run>-dr<k>-<PNR> / <run>-dl<k>-<PNR> match neither the original nor the replay pattern, so 11's
original_rows and replay_rows do not move. State: day10/runs/<run>.drills.json. Exit: 0 sent | 1 AWS/HTTP | 2 arguments.
"""
import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import capstone_flow as cf  # noqa: E402

UNKNOWN_TICKET = "098-0000000000"


def next_k(drills, kind):
    return 1 + sum(1 for d in drills if d["kind"] == kind)


def conflict_body(state, pnr=None):
    """The tampered resend (pure). Never the high-value PNR: its open review is the H1 evidence."""
    pnrs = [p for p in sorted(state["events"]) if state["classes"][p] != "high"]
    pnr = pnr or pnrs[0]
    if state["classes"].get(pnr) == "high":
        raise SystemExit("refusing the high-value PNR: keep its review evidence clean")
    ev = dict(state["events"][pnr])
    ts = datetime.strptime(ev["cancellation_timestamp"], "%Y-%m-%dT%H:%M:%SZ") + timedelta(seconds=1)
    ev["cancellation_timestamp"] = ts.strftime("%Y-%m-%dT%H:%M:%SZ")
    return pnr, ev


def poison_body(state, k):
    """A valid v1 event for a ticket no booking record knows (pure)."""
    any_ev = next(iter(state["events"].values()))
    pnr = f"DRILL{k}"[:6]
    return pnr, {**any_ev, "event_id": f"drl-{state['run']}-{k}", "pnr": pnr, "ticket_number": UNKNOWN_TICKET}


def dispose(run, yes):
    """Disposition of the poison drill (queues.sh rule: delete ONE verified message). Only messages whose
    correlation_id is one of THIS run's poison drills are touched; everything else becomes visible again at once."""
    import boto3
    df = cf.RUNS / f"{run}.drills.json"
    ours = {d["correlation_id"] for d in (json.loads(df.read_text()) if df.exists() else []) if d["kind"] == "poison"}
    if not ours:
        print("no poison drill recorded for this run")
        return 2
    cf.need_env("DLQ")
    sqs, found, seen = boto3.client("sqs"), 0, set()
    for _ in range(10):
        r = sqs.receive_message(QueueUrl=os.environ["DLQ"], MaxNumberOfMessages=10, VisibilityTimeout=30,
                                MessageAttributeNames=["correlation_id"], WaitTimeSeconds=1)
        msgs = r.get("Messages", [])
        if not msgs or all(m["MessageId"] in seen for m in msgs):
            break
        for m in msgs:
            first = m["MessageId"] not in seen
            seen.add(m["MessageId"])
            cid = m.get("MessageAttributes", {}).get("correlation_id", {}).get("StringValue")
            if cid in ours and first:
                found += 1
                print(f"  DLQ        {m['MessageId']}  correlation={cid}  " + ("DELETED" if yes else "found (not deleted)"))
                if yes:
                    sqs.delete_message(QueueUrl=os.environ["DLQ"], ReceiptHandle=m["ReceiptHandle"])
                    continue
            sqs.change_message_visibility(QueueUrl=os.environ["DLQ"], ReceiptHandle=m["ReceiptHandle"], VisibilityTimeout=0)
    print(f"  dispose    {found} poison message(s) of {run} in the DLQ; {len(seen) - found} other message(s) left untouched")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--conflict", action="store_true")
    ap.add_argument("--poison", action="store_true")
    ap.add_argument("--pnr", help="conflict: which PNR (default: first non-high-value)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--dispose", action="store_true", help="find our poison message(s) in the DLQ by correlation id")
    ap.add_argument("--yes", action="store_true", help="with --dispose: delete the verified message(s)")
    a = ap.parse_args(argv)
    if a.dispose:
        return dispose(a.run, a.yes)
    if a.conflict == a.poison:
        print("choose exactly one: --conflict or --poison")
        return 2
    sf = cf.RUNS / f"{a.run}.json"
    if not sf.exists():
        print(f"no state file {sf.name}")
        return 2
    state = json.loads(sf.read_text())
    df = cf.RUNS / f"{a.run}.drills.json"
    drills = json.loads(df.read_text()) if df.exists() else []
    kind = "conflict" if a.conflict else "poison"
    k = next_k(drills, kind)
    if a.conflict:
        pnr, ev = conflict_body(state, a.pnr)
        cid = f"{a.run}-dr{k}-{pnr}"
    else:
        pnr, ev = poison_body(state, k)
        cid = f"{a.run}-dl{k}-{pnr}"
    validate = cf.contract.load_validator(cf.SCHEMA)
    if cf.contract.validate(json.dumps(ev), validate)[1]:
        print("drill body fails the v1 schema: not sent")
        return 2
    sha = cf.hashlib.sha256(cf.canonical(ev)).hexdigest()
    print(f"  drill      {kind} k={k}  event_id={ev['event_id']}  correlation={cid}  payload_sha256={sha[:8]}")
    if a.dry_run:
        return 0
    cf.need_env("API", "KEY")
    code, attempts = cf.post_with_retry(os.environ["API"], os.environ["KEY"], cid, cf.canonical(ev))
    drills.append({"kind": kind, "k": k, "event_id": ev["event_id"], "correlation_id": cid, "http": code,
                   "payload_sha256": sha})
    df.write_text(json.dumps(drills, indent=1))
    print(f"  sent       HTTP {code} (attempts {attempts})")
    if code != 200:
        return 1
    if a.conflict:
        print(f"  expect     2 min: insights.py trace 10 --run {cid} -> refund.conflict; then sql 11 (conflicts 1), 12 (0 rows), 15 (H3_CONFLICT)")
    else:
        print(f"  expect     12-15 min: insights.py trace 20 --run {cid} -> event.retrying x4, event.dead_lettering;")
        print("             bash day9/scripts/queues.sh (DLQ 1); python3 day8/scripts/inbox.py $OPS (dlq-not-empty ALARM)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
