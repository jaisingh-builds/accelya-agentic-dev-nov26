#!/usr/bin/env python3
"""Lab 3, the debugging lab: break YOUR estate in one sealed way, find it from CloudWatch alone, then put it back.

    python3 day9/scripts/incident.py inject <code>     # the trainer gives you a code; it doesn't tell you what it breaks
    python3 day9/scripts/incident.py status            # is an incident active, since when
    python3 day9/scripts/incident.py reveal            # AFTER your incident note is committed: what was broken
    python3 day9/scripts/incident.py restore           # put the estate back exactly as it was

The faults are sealed (encoded) on purpose. Reading this file to decode them defeats the lab: the point is to
find the failing boundary from logs, metrics and alarms, the way on-call does at 3 a.m. with no diff to read.
Every fault is a configuration change outside CloudFormation (drift), so a redeploy would also undo it.
Only one incident at a time; the state lives in day9/runs/.incident (encoded too).
"""
import base64
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import boto3

ROOT = Path(__file__).resolve().parents[2]
STATE = ROOT / "day9" / "runs" / ".incident"
SEALED = ("eyJBMyI6IHsia2luZCI6ICJlbnYiLCAidGFyZ2V0IjogImRlY2lkZXIiLCAia2V5IjogIkFDQ0VQVEVEX1NDSEVNQV9WRVJTSU9OUyIsICJ2YW"
          "x1ZSI6ICI5LjkiLCAidGV4dCI6ICJUaGUgZGVjaWRlcidzIEFDQ0VQVEVEX1NDSEVNQV9WRVJTSU9OUyB3YXMgc2V0IHRvIDkuOTogZXZlcnkg"
          "MS4wIGV2ZW50IGlzIHVuc3VwcG9ydGVkLCByZXRyaWVkLCBhbmQgaG9sZHMgaXRzIFBOUiBncm91cC4gQm91bmRhcnk6IHNxcyhyZWZ1bmRfZX"
          "ZlbnRzKS0+bGFtYmRhKHJlZnVuZF9kZWNpZGVyKS4gRXZpZGVuY2U6IFdBUk5JTkcvRVJST1IgZXZlbnQudW5zdXBwb3J0ZWRfdmVyc2lvbiBs"
          "aW5lcywgcXVldWUgYWdlIHJpc2luZywgdGhlIG9sZGVzdC1tZXNzYWdlLWFnZSBhbGFybS4ifSwgIkI3IjogeyJraW5kIjogImVudiIsICJ0YX"
          "JnZXQiOiAiZGVjaWRlciIsICJrZXkiOiAiTU9ERUxfVElNRU9VVF9NUyIsICJ2YWx1ZSI6ICIxIiwgInRleHQiOiAiVGhlIGRlY2lkZXIncyBN"
          "T0RFTF9USU1FT1VUX01TIHdhcyBzZXQgdG8gMTogZXZlcnkgbW9kZWwgY2FsbCB0aW1lcyBvdXQgYW5kIGV2ZXJ5IEFQUFJPVkUgYmVjb21lcy"
          "BNQU5VQUxfUkVWSUVXIFItTk9NT0RFTC4gQm91bmRhcnk6IGxhbWJkYShyZWZ1bmRfZGVjaWRlciktPnNhZ2VtYWtlcihyZWZ1bmRfcmlzayku"
          "IEV2aWRlbmNlOiBXQVJOSU5HIGluZmVyZW5jZS5mYWlsZWQgd2l0aCBlcnJvcl9jb2RlIHRpbWVvdXQsIHRoZSBFTUYgbm9fbW9kZWwgc2hhcm"
          "UsIHRoZSBpbmZlcmVuY2UgZXJyb3IgcmF0ZSBhbGFybTsgdGhlIGVuZHBvaW50J3Mgb3duIG1ldHJpY3Mgbm9ybWFsLiJ9LCAiQzIiOiB7Imtp"
          "bmQiOiAidGFza2RlZiIsICJ0YXJnZXQiOiAiY29udGFpbmVyIiwgImtleSI6ICJJTlBVVF9QUkVGSVgiLCAidmFsdWUiOiAidmFsaWRhdGVkLX"
          "YyLyIsICJ0ZXh0IjogIkEgbmV3IHRhc2sgZGVmaW5pdGlvbiByZXZpc2lvbiBwb2ludHMgdGhlIGVucmljaCBqb2IncyBJTlBVVF9QUkVGSVgg"
          "YXQgdmFsaWRhdGVkLXYyLywgYSBwcmVmaXggaXRzIHRhc2sgcm9sZSBtYXkgbm90IHJlYWQ6IHRoZSBqb2IgZmFpbHMgYXQgb25jZSB3aXRoIG"
          "V4aXQgY29kZSAxLiBCb3VuZGFyeTogZWNzKGVucmljaCktPnMzKHZhbGlkYXRlZC8pLiBFdmlkZW5jZTogRVJST1Igam9iLmZhaWxlZCB3aXRo"
          "IGVycm9yX2NvZGUgQWNjZXNzRGVuaWVkLCB0aGUgdGFzayBldmVudCBpbiB0aGUgb3BzIGluYm94IChleGl0PTEsIHRhc2sgZGVmaW5pdGlvbi"
          "A6MiksIHRoZSBjb250YWluZXIgdGFzayBmYWlsdXJlIGFsYXJtLiJ9LCAiRDUiOiB7ImtpbmQiOiAiZW52IiwgInRhcmdldCI6ICJkZWNpZGVy"
          "IiwgImtleSI6ICJERUNJU0lPTlNfU1RSRUFNIiwgInZhbHVlIjogIj9yZWZ1bmQtZGVjaXNpb256IiwgInRleHQiOiAiVGhlIGRlY2lkZXIncy"
          "BERUNJU0lPTlNfU1RSRUFNIHBvaW50cyBhdCBhIEZpcmVob3NlIHN0cmVhbSBpdCBtYXkgbm90IHdyaXRlIHRvIChpdCBkb2Vzbid0IGV4aXN0"
          "KTogZGVjaXNpb25zIGFyZSBjb21taXR0ZWQgKHN0ZXAgNWYpIGJ1dCB0aGUgZW1pdCAoNWcpIGlzIGRlbmllZCwgc28gZXZlcnkgcmVjb3JkIG"
          "lzIHJldHJpZWQgYW5kIGl0cyBQTlIgZ3JvdXAgaGVsZC4gQm91bmRhcnk6IGxhbWJkYShyZWZ1bmRfZGVjaWRlciktPmZpcmVob3NlKGRlY2lz"
          "aW9ucykuIEV2aWRlbmNlOiBFUlJPUiBldmVudC5yZXRyeWluZyB3aXRoIGVycm9yX3R5cGUgQ2xpZW50RXJyb3IsIHF1ZXVlIGFnZSByaXNpbm"
          "csIHRoZSBvbGRlc3QtbWVzc2FnZS1hZ2UgYWxhcm0gYWZ0ZXIgYWJvdXQgNyBtaW51dGVzLiJ9LCAiRTgiOiB7ImtpbmQiOiAiY29uY3VycmVu"
          "Y3kiLCAidGFyZ2V0IjogImJhdGNoIiwgImtleSI6ICJyZXNlcnZlZCIsICJ2YWx1ZSI6IDAsICJ0ZXh0IjogIlRoZSBiYXRjaCBwcm9jZXNzb3"
          "IncyByZXNlcnZlZCBjb25jdXJyZW5jeSB3YXMgc2V0IHRvIDA6IGV2ZXJ5IFMzIHVwbG9hZCBpcyByZWZ1c2VkIGJlZm9yZSB0aGUgZnVuY3Rp"
          "b24gcnVucywgYW5kIExhbWJkYSBkcm9wcyB0aGUgZXZlbnQgdG8gdGhlIHByb2Nlc3NvciBETFEgYXQgb25jZS4gQm91bmRhcnk6IHMzKHJhdy"
          "8pLT5sYW1iZGEocHJvY2Vzc29yKS4gRXZpZGVuY2U6IE5PIGxvZyBsaW5lcyBhdCBhbGwgKHNpbGVuY2UpLCBBc3luY0V2ZW50c0Ryb3BwZWQg"
          "PiAwIChub3QgVGhyb3R0bGVzKSwgYSBtZXNzYWdlIG9uIHRoZSBwcm9jZXNzb3IgRExRLCB0aGUgYmF0Y2ggZmFpbHVyZXMgYWxhcm0uIn19")


def faults():
    return json.loads(base64.b64decode(SEALED))


def names(learner):
    return {"decider": f"accelya-m8-{learner}-refund-decider", "batch": f"accelya-m4-{learner}-processor",
            "container": f"accelya-m5-{learner}-enrich", "cluster": f"accelya-m5-{learner}"}


def save(state):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(base64.b64encode(json.dumps(state).encode()).decode())


def load():
    return json.loads(base64.b64decode(STATE.read_text())) if STATE.exists() else None


def set_env(fn, key, value):
    lam = boto3.client("lambda")
    env = lam.get_function_configuration(FunctionName=fn)["Environment"]["Variables"]
    old = env.get(key)
    env[key] = value
    lam.update_function_configuration(FunctionName=fn, Environment={"Variables": env})
    lam.get_waiter("function_updated_v2").wait(FunctionName=fn)
    return old


def inject(code, learner):
    if load():
        sys.exit("an incident is already active: restore it first (incident.py restore)")
    f = faults().get(code.upper())
    if not f:
        sys.exit("unknown code: ask the trainer for yours")
    n = names(learner)
    state = {"code": code.upper(), "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "learner": learner}
    if f["kind"] == "env":
        value = f["value"].replace("?", f"accelya-m8-{learner}-") if f["value"].startswith("?") else f["value"]
        state["old"] = set_env(n[f["target"]], f["key"], value)
    elif f["kind"] == "concurrency":
        boto3.client("lambda").put_function_concurrency(FunctionName=n["batch"], ReservedConcurrentExecutions=f["value"])
    elif f["kind"] == "taskdef":
        ecs = boto3.client("ecs")
        td = ecs.describe_task_definition(taskDefinition=n["container"])["taskDefinition"]
        for k in ("taskDefinitionArn", "revision", "status", "requiresAttributes", "compatibilities", "registeredAt",
                  "registeredBy", "deregisteredAt"):
            td.pop(k, None)
        for c in td["containerDefinitions"]:
            c["environment"] = [e for e in c.get("environment", []) if e["name"] != f["key"]] + [{"name": f["key"], "value": f["value"]}]
        state["revision"] = ecs.register_task_definition(**td)["taskDefinition"]["taskDefinitionArn"]
    save(state)
    print(f"incident {state['code']} injected at {state['at']}. Now: traffic.py with a new run id, then find it from CloudWatch.")


def restore():
    state = load()
    if not state:
        print("no active incident"); return
    f, n = faults()[state["code"]], names(state["learner"])
    if f["kind"] == "env":
        lam = boto3.client("lambda")
        env = lam.get_function_configuration(FunctionName=n[f["target"]])["Environment"]["Variables"]
        if state.get("old") is None:
            env.pop(f["key"], None)
        else:
            env[f["key"]] = state["old"]
        lam.update_function_configuration(FunctionName=n[f["target"]], Environment={"Variables": env})
        lam.get_waiter("function_updated_v2").wait(FunctionName=n[f["target"]])
    elif f["kind"] == "concurrency":
        boto3.client("lambda").delete_function_concurrency(FunctionName=n["batch"])
    elif f["kind"] == "taskdef":
        boto3.client("ecs").deregister_task_definition(taskDefinition=state["revision"])
    STATE.unlink()
    print(f"incident {state['code']} restored at {datetime.now(timezone.utc).strftime('%H:%M:%SZ')}. "
          "Watch the alarms return to OK (alarms.py); held events drain on their own.")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("inject", "status", "reveal", "restore"):
        print(__doc__); return 2
    import os
    learner = os.environ.get("L")
    cmd = sys.argv[1]
    if cmd == "inject":
        if len(sys.argv) != 3 or not learner:
            sys.exit("usage: incident.py inject <code>   (after source day9/scripts/env.sh <your-id>)")
        inject(sys.argv[2], learner)
    elif cmd == "status":
        s = load()
        print(f"incident {s['code']} active since {s['at']}" if s else "no active incident")
    elif cmd == "reveal":
        s = load()
        if not s:
            print("no active incident to reveal"); return 0
        print(f"{s['code']}: {faults()[s['code']]['text']}")
    else:
        restore()
    time.sleep(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
