#!/usr/bin/env python3
"""Lab 1 (R1 + R2): booking -> ticket issue -> m4 -> m5 -> cancellations, as ONE resumable run.

    source day10/scripts/env.sh $L
    python3 day10/capstone/capstone_flow.py --run $L-d10-001
    python3 day10/capstone/capstone_flow.py --run $L-d10-001 --plan      # no AWS: show the pick and pre-check the CSV

Design: day10/design/m10-plan-rohitb.md section 3.1. Steps: 0 start, 1 pick, 2 file, 3 m4, 4 copy 4->5, 5 m5, 6 warm,
7 POST, 8 next. State: day10/runs/<run>.json (gitignored). Same run id, same UTC day = resume. There is no restart flag:
use a new run id. Prints identifiers and counts only (AGENTS.md: no names, emails or amounts in output).

Exit: 0 done | 1 AWS error | 2 arguments/environment/state from another day | 10 pick or pre-check failed |
11 m4 | 12 copy 4->5 | 13 m5 | 14 model not warm | 15 API refused an event (4xx) | 16 API retries exhausted.
"""
import argparse
import csv
import hashlib
import http.client
import io
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in ("day8/src/decider", "day4/src/processor", "day9/scripts", "day8/scripts"):
    sys.path.insert(0, str(ROOT / _p))

import boto3  # noqa: E402
from botocore.config import Config  # noqa: E402
from botocore.exceptions import BotoCoreError, ClientError  # noqa: E402

import contract  # noqa: E402  (decider: event schema check)
import decide as decider  # noqa: E402  (decider: the pure decision function)
import invoke_model  # noqa: E402  (Day 8: model call + sample features)
import ref_data  # noqa: E402  (decider: pinned reference data)
import traffic  # noqa: E402  (Day 9: used_tickets, cancellation, container)
import validator  # noqa: E402  (Day 4: the rules m4 runs)

RUNS = ROOT / "day10" / "runs"
RULES = ROOT / "day4" / "src" / "processor" / "rules" / "validation_rules.json"
VREF = ROOT / "day4" / "src" / "processor" / "rules" / "ref"
DREF = ROOT / "day8" / "src" / "decider" / "ref"
SCHEMA = ROOT / "day8" / "src" / "decider" / "schemas" / "cancellation-event.v1.json"
COLUMNS = ["pnr", "ticket_number", "airline_code", "fare_class", "od_pair", "issue_date", "fare_amount", "currency",
           "agency_iata"]
RUN_RE = re.compile(r"^[a-z0-9]+-d10-[0-9]{3}$")
FRESH_TICKET = {"state": "NONE", "version": 0, "last_event_ts": None, "last_event_id": None}
AGENCY_IATA = "24924614"       # one synthetic 8-digit code from the Day 3 sample file (bookings.json has none)
MIX = (("high", 1), ("saver", 1), ("other", 4))
WARM_MAX_MS = 2000             # the decider's model timeout (ModelTimeoutMs)
MANIFEST_WAIT_S, MANIFEST_POLL_S = 420, 5


class Stop(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code, self.msg = code, msg


def say(msg):
    print(msg, flush=True)


# ---------- pure helpers (offline self-checks cover these) ----------
def check_run(run):
    if not RUN_RE.match(run) or len(run) > 29:
        raise Stop(2, "run id must look like <id>-d10-NNN (letters/digits, at most 29 characters)")


def canonical(event):
    return json.dumps(event, sort_keys=True, separators=(",", ":")).encode()


def file_name(run, day):
    return f"ticket_issue_AI_{day}_{run}.csv"


def event_body(run, ticket, ts):
    """The frozen cancellation: Day 9's builder, minus name/email (D3), our event id and one timestamp (D2)."""
    ev = traffic.cancellation(ticket)
    ev.pop("passenger_name", None)
    ev.pop("contact_email", None)
    ev["event_id"] = f"evt-{run}-{ev['pnr']}"
    ev["cancellation_timestamp"] = ts
    return ev


def csv_row(ticket, booking, day):
    return {"pnr": booking["pnr"], "ticket_number": ticket, "airline_code": booking["airline_code"],
            "fare_class": booking["fare_class"], "od_pair": booking["od_pair"], "issue_date": day,
            "fare_amount": booking["fare_amount"], "currency": booking["currency"], "agency_iata": AGENCY_IATA}


def csv_bytes(rows):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue().encode()


def precheck(name, data, vrules):
    """Day 4's own classify on the exact bytes. Returns (n_rows, problems). Dict rows: the rules use row.get."""
    fr, rules, _ = vrules
    ref, _ = validator.load_ref(VREF)
    text = data.decode()
    header = next(csv.reader(io.StringIO(text)))
    records = list(csv.DictReader(io.StringIO(text)))
    file_res, results = validator.classify(validator.business_date(name), header, records, fr, rules, ref)
    if file_res["route"] != "accepted":
        return len(records), [f"file {file_res.get('rule')}"]
    bad = [f"line {r['line']}: {r['route']} {r['rule']}" for r in results if r["route"] not in ("validated", "flagged")]
    return len(records), bad


def pick(run, bookings, used, dref, vrules, day, ts):
    """6 tickets: 1 R-HIGHVALUE, 1 R-SAVER, 4 R-FLEX/R-BUSINESS. Classified by the decider's own pure decide()."""
    used_pnrs = {bookings[t]["pnr"] for t in used if t in bookings}
    earliest = date.fromisoformat(day) + timedelta(days=2)
    pools = {"high": [], "saver": [], "other": []}
    for t in sorted(bookings):
        b = bookings[t]
        if t in used or b["pnr"] in used_pnrs or b["airline_code"] != "AI":
            continue
        if date.fromisoformat(b["journey_date"]) < earliest:
            continue
        d = decider.decide(event_body(run, t, ts), dict(FRESH_TICKET), b, dref)
        kind = {("MANUAL_REVIEW", "R-HIGHVALUE"): "high", ("APPROVE", "R-SAVER"): "saver",
                ("APPROVE", "R-FLEX"): "other", ("APPROVE", "R-BUSINESS"): "other"}.get((d.decision, d.refund_rule_id))
        if kind is None:
            continue
        _, bad = precheck(file_name(run, day), csv_bytes([csv_row(t, b, day)]), vrules)
        if not bad:
            pools[kind].append(t)
    rnd, picks, pnrs = random.Random(run), [], set()
    for kind, n in MIX:
        rnd.shuffle(pools[kind])
        got = 0
        for t in pools[kind]:
            if bookings[t]["pnr"] not in pnrs and got < n:
                picks.append((t, kind))
                pnrs.add(bookings[t]["pnr"])
                got += 1
        if got < n:
            raise Stop(10, f"not enough free {kind} bookings ({got}/{n}); journeys are running out: use an earlier day")
    return sorted(picks, key=lambda p: bookings[p[0]]["pnr"])


def manifest_problems(m, sha, rows):
    """Step 3 gate on the m4 manifest (pure)."""
    if m.get("source_sha256") != sha:
        return ["manifest is for another file"]
    out = []
    if m.get("file_route") != "accepted":
        out.append(f"file_route={m.get('file_route')}")
    if m.get("balanced") is not True:
        out.append("not balanced")
    if m.get("rows_in") != rows:
        out.append(f"rows_in={m.get('rows_in')}")
    if (m.get("validated", 0) + m.get("flagged", 0)) != rows:
        out.append("validated+flagged != rows")
    if m.get("duplicates"):
        out.append("duplicates")
    if m.get("quarantined"):
        out.append("quarantined rows")
    return out


def curated_problems(m, run, settle):
    """Step 5 gate on the m5 curated manifest (pure)."""
    out = []
    if m.get("correlation_id") != f"{run}-job":
        out.append("manifest is not from my job")
    if m.get("balanced") is not True:
        out.append("not balanced")
    if not any(k.startswith(f"settlement_date={settle}/airline_code=AI") for k in m.get("partitions", {})):
        out.append("my settlement partition is missing")
    return out


def settlement_date(day):
    d = date.fromisoformat(day)
    return (d + timedelta(days=6 - d.weekday() + 5)).isoformat()     # the Friday after the issue week (enrich.py:98)


def http_post(url, key, cid, data, timeout=15, opener=urllib.request.urlopen):
    req = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type": "application/json", "x-api-key": key, "X-Correlation-Id": cid})
    try:
        with opener(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (OSError, http.client.HTTPException):                     # URLError, timeout, reset, remote closed
        return None                                                    # network error: retried with the same bytes


def post_with_retry(url, key, cid, data, post=http_post, sleep=time.sleep):
    """Same bytes every time (safe: FIFO dedup on event_id, then the decider's step 5b). Returns (code, attempts)."""
    for attempt, wait in enumerate((2, 4, None), 1):
        code = post(url, key, cid, data)
        if code == 200 or (code is not None and code != 429 and code < 500):
            return code, attempt
        if wait is None:
            return code, attempt
        sleep(wait)


# ---------- state ----------
def load_state(run):
    p = RUNS / f"{run}.json"
    return json.loads(p.read_text()) if p.exists() else None


def save_state(st):
    RUNS.mkdir(parents=True, exist_ok=True)
    p = RUNS / f"{st['run']}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1, sort_keys=True))
    tmp.replace(p)


# ---------- AWS steps ----------
def need_env(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise Stop(2, f"{', '.join(missing)} not set: source day10/scripts/env.sh <id> (estate deployed?)")


def s3_json(s3, bucket, key):
    try:
        return json.loads(s3.get_object(Bucket=bucket, Key=key)["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def s3_sha(s3, bucket, key):
    try:
        body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return hashlib.sha256(body).hexdigest()


def step_m4(st, s3, data, mkey):
    run, name = st["run"], st["file"]
    m = s3_json(s3, os.environ["B4"], mkey)
    if m and m.get("source_sha256") == st["sha256"]:
        say("  3 m4       manifest already holds this file: upload skipped")
    else:
        s3.put_object(Bucket=os.environ["B4"], Key=f"raw/{name}", Body=data,
                      Metadata={"correlation-id": f"{run}-batch"})
        say(f"  3 m4       uploaded raw/{name} (correlation {run}-batch); waiting for the manifest")
        end = time.monotonic() + MANIFEST_WAIT_S
        while True:
            m = s3_json(s3, os.environ["B4"], mkey)
            if m and m.get("source_sha256") == st["sha256"]:
                break
            if time.monotonic() > end:
                raise Stop(11, f"no manifest after {MANIFEST_WAIT_S}s: run `bash day9/scripts/queues.sh`, then re-run the same run id")
            time.sleep(MANIFEST_POLL_S)
    bad = manifest_problems(m, st["sha256"], len(st["tickets"]))
    if bad:
        raise Stop(11, "manifest gate failed: " + "; ".join(bad))
    if m.get("correlation_id") != f"{run}-batch":
        say("  WARNING    manifest correlation_id differs: the m4 lines will not be in the trace")
    say(f"  3 m4       gate OK: accepted, balanced, rows_in={m['rows_in']}, validated={m['validated']}, flagged={m['flagged']}")


def step_copy(st, s3):
    k = f"validated/business_date={st['business_date']}/{st['file']}"
    src, dst = os.environ["B4"], os.environ["B5"]
    want = s3_sha(s3, src, k)
    have = s3_sha(s3, dst, k)
    if have is not None and have != want:
        raise Stop(12, f"{k} already exists in the m5 bucket with different bytes: never overwritten, use a new run id")
    if have is None:
        s3.copy_object(Bucket=dst, Key=k, CopySource={"Bucket": src, "Key": k})
    if s3_sha(s3, dst, k) != want:
        raise Stop(12, "copy verification failed: sha256 differs")
    meta = s3.head_object(Bucket=dst, Key=k).get("Metadata", {})
    if meta.get("correlation-id") != f"{st['run']}-batch":
        raise Stop(12, "copy lost the correlation-id metadata")
    say(f"  4 wire     {k}  sha256={want[:12]}  same in m4 and m5, correlation-id kept")


def step_m5(st, s3):
    run = st["run"]
    ck = "manifests/curated/ticket_issue.manifest.json"
    settle = settlement_date(st["business_date"])
    m = s3_json(s3, os.environ["B5"], ck)
    if m and m.get("correlation_id") == f"{run}-job":
        say("  5 m5       curated manifest already from my job: task skipped")
    else:
        tid = traffic.container(run)
        if tid.startswith("run-task failed:"):
            raise Stop(13, tid)
        st["task_id"] = tid
        save_state(st)
        ecs = boto3.client("ecs")
        say(f"  5 m5       task {tid} started (correlation {run}-job); waiting for STOPPED")
        try:
            ecs.get_waiter("tasks_stopped").wait(cluster=os.environ["CL5"], tasks=[tid],
                                                 WaiterConfig={"Delay": 10, "MaxAttempts": 48})
        except Exception as e:  # noqa: BLE001 - WaiterError: timeout is the only case the user can act on
            raise Stop(13, f"task did not stop in 8 min ({type(e).__name__})") from e
        t = ecs.describe_tasks(cluster=os.environ["CL5"], tasks=[tid])["tasks"][0]
        code = next((c.get("exitCode") for c in t["containers"] if c["name"] == "enrich"), None)
        if code != 0:
            meaning = {2: "config error", 3: "no input files", 4: "rows in != rows out"}.get(code, "see logs")
            raise Stop(13, f"enrich exit {code} ({meaning}); stoppedReason={t.get('stoppedReason')}")
        m = s3_json(s3, os.environ["B5"], ck)
    bad = curated_problems(m or {}, run, settle)
    if bad:
        raise Stop(13, "curated manifest gate failed: " + "; ".join(bad))
    say(f"  5 m5       gate OK: job {run}-job, balanced, partition settlement_date={settle}/airline_code=AI present")


def step_warm(st):
    client = boto3.client("sagemaker-runtime", config=Config(read_timeout=60, retries={"total_max_attempts": 1, "mode": "standard"}))
    body = json.dumps({"features": invoke_model.SAMPLE})
    import concurrent.futures
    for attempt in (1, 2):
        for rnd in (1, 2):
            with concurrent.futures.ThreadPoolExecutor(5) as pool:
                res = list(pool.map(lambda _: invoke_model.call(client, os.environ["EP"], body), range(5)))
        ms = [r[0] for r in res]
        if all(r[2] is None for r in res) and max(ms) < WARM_MAX_MS:
            st["warm_ms"] = ms
            say(f"  6 warm     round 2 all OK, max {max(ms)} ms (< {WARM_MAX_MS})")
            return
        say(f"  6 warm     not warm yet (max {max(ms)} ms, errors {sum(1 for r in res if r[2])}); " + ("waiting 20 s" if attempt == 1 else ""))
        if attempt == 1:
            time.sleep(20)
    raise Stop(14, "model not warm: nothing POSTed (a cold start would give R-NOMODEL, final for the event)")


def step_post(st):
    sent = traffic.SENT
    sent.parent.mkdir(parents=True, exist_ok=True)
    if not st.get("sent_written"):
        with sent.open("a") as f:                       # only now: a failure before this must not burn scarce tickets
            f.write("".join(t + "\n" for t in st["tickets"]))
        st["sent_written"] = True
        save_state(st)
    for pnr in sorted(st["events"]):
        if st["http"].get(pnr) == 200:
            continue
        ev = st["events"][pnr]
        code, attempts = post_with_retry(os.environ["API"], os.environ["KEY"], f"{st['run']}-{pnr}", canonical(ev))
        st["http"][pnr] = code
        save_state(st)
        say(f"  7 post     {pnr}  HTTP {code}  attempts={attempts}")
        if code != 200:
            raise Stop(16 if code is None or code == 429 or code >= 500 else 15,
                       f"{pnr}: HTTP {code}" + (" (retries exhausted: re-run the same run id today)" if code is None or code == 429 or code >= 500 else " (API refused the event)"))


def next_steps(run):
    say(f"""  8 next     A 200 means queued, not decided. Wait 2 minutes (Insights lag + 60 s Firehose buffer), then:
             python3 day9/scripts/insights.py trace 30 --run {run}
             python3 day9/scripts/insights.py trace 30 --run {run}-<PNR>
             python3 day10/scripts/athena10.py day10/capstone/sql/11_reconcile.sql --run {run}
             bash day9/scripts/queues.sh        # only if an event is MISSING
             python3 day8/scripts/inbox.py $INBOX   # review inbox (it deletes what it prints)""")


# ---------- main ----------
def build_state(run, day, ts, bookings, used, dref, vrules):
    picks = pick(run, bookings, used, dref, vrules, day, ts)
    tickets = [t for t, _ in picks]
    data = csv_bytes([csv_row(t, bookings[t], day) for t in tickets])
    name = file_name(run, day)
    n, bad = precheck(name, data, vrules)
    if bad:
        raise Stop(10, "CSV pre-check failed: " + "; ".join(bad))
    validate = contract.load_validator(SCHEMA)
    events = {}
    for t in tickets:
        ev = event_body(run, t, ts)
        _, err = contract.validate(json.dumps(ev), validate)
        if err:
            raise Stop(10, f"event for {bookings[t]['pnr']} fails the v1 schema: {err}")
        events[bookings[t]["pnr"]] = ev
    return {"run": run, "utc_day": day, "business_date": day, "file": name, "sha256": hashlib.sha256(data).hexdigest(),
            "tickets": tickets, "classes": {bookings[t]["pnr"]: k for t, k in picks}, "events": events,
            "http": {}, "agency_iata": AGENCY_IATA}, data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run", required=True)
    ap.add_argument("--plan", action="store_true", help="no AWS: show the pick and pre-check the CSV, write nothing")
    a = ap.parse_args(argv)
    try:
        check_run(a.run)
        now = datetime.now(timezone.utc)
        day, ts = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%dT%H:%M:%SZ")
        bookings = traffic.BOOKINGS
        dref = ref_data.load_ref(DREF)
        vrules = validator.load_rules(RULES)
        sent = set(traffic.SENT.read_text().split()) if traffic.SENT.exists() else set()
        if a.plan:
            st, data = build_state(a.run, day, ts, bookings, sent, dref, vrules)
            say(f"plan {a.run} (used = day9/runs/.sent only; the real run also excludes $TICKETS)")
            for t in st["tickets"]:
                b = bookings[t]
                say(f"  {b['pnr']}  {st['classes'][b['pnr']]:<5}  journey {b['journey_date']}  {b['fare_class']}")
            say(f"  file {st['file']}  sha256={st['sha256'][:12]}  pre-check OK, 6 events pass the v1 schema")
            return 0
        need_env("API", "KEY", "TICKETS", "B4", "B5", "CL5", "TD5", "SUBNET5", "SG5", "EP")
        s3 = boto3.client("s3")
        st = load_state(a.run)
        if st and st["utc_day"] != day:
            raise Stop(2, f"state is from {st['utc_day']}: the business date no longer holds, use a new run id")
        if st is None:
            mk = f"manifests/business_date={day}/{file_name(a.run, day)}.manifest.json"
            if s3_json(s3, os.environ["B4"], mk) is not None:
                raise Stop(2, "this run id was used before (m4 has its manifest) but its state file is gone: use a new run id")
            used = traffic.used_tickets(os.environ["TICKETS"]) | sent
            st, data = build_state(a.run, day, ts, bookings, used, dref, vrules)
            save_state(st)
            say(f"  1-2 pick   6 tickets frozen: {st['classes']}")
            say(f"  2 file     {st['file']}  sha256={st['sha256'][:12]}  pre-check OK")
        else:
            data = csv_bytes([csv_row(t, bookings[t], st["business_date"]) for t in st["tickets"]])
            if hashlib.sha256(data).hexdigest() != st["sha256"]:
                raise Stop(2, "state file and rebuilt CSV differ: use a new run id")
            say(f"  resume     {a.run} (same UTC day): steps 3-5 are verified and skipped if they hold")
        step_m4(st, s3, data, f"manifests/business_date={st['business_date']}/{st['file']}.manifest.json")
        step_copy(st, s3)
        step_m5(st, s3)
        step_warm(st)
        save_state(st)
        step_post(st)
        next_steps(a.run)
        return 0
    except Stop as e:
        print(f"STOP ({e.code}): {e.msg}")
        return e.code
    except (ClientError, BotoCoreError) as e:
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        print(f"AWS error: {type(e).__name__} {code}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
