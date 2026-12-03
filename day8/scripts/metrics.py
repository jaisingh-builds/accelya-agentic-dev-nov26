#!/usr/bin/env python3
"""The EMF metrics, read back from CloudWatch: proof they came from the log lines alone (Lab 4, Lab 5).

    python3 day8/scripts/metrics.py 30         # last 30 minutes; waits up to 3 minutes for the first datapoints
Prints:
  1. the decider role's permissions: cloudwatch:PutMetricData is NOT there, so no code could have called it
  2. Accelya/Refunds recommendation_count per recommendation (Sum) and inference_ms (Average, Maximum)
  3. the same count per model_version: a change in the mix after a deployment is attributable to that version
"""
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import boto3

NS = "Accelya/Refunds"


def role_actions(fn):
    iam = boto3.client("iam")
    role = boto3.client("lambda").get_function_configuration(FunctionName=fn)["Role"].rsplit("/", 1)[-1]
    actions = set()
    for name in iam.list_role_policies(RoleName=role)["PolicyNames"]:
        doc = iam.get_role_policy(RoleName=role, PolicyName=name)["PolicyDocument"]
        doc = json.loads(unquote(doc)) if isinstance(doc, str) else doc
        for st in doc["Statement"]:
            a = st.get("Action", [])
            actions |= set([a] if isinstance(a, str) else a)
    for p in iam.list_attached_role_policies(RoleName=role)["AttachedPolicies"]:
        actions.add(f"(managed) {p['PolicyName']}")
    return role, sorted(actions)


def series(cw, dims, minutes):
    end = datetime.now(timezone.utc)
    queries, labels = [], []
    for i, d in enumerate(dims):
        dd = [{"Name": k, "Value": v} for k, v in d.items()]
        for stat, metric in (("Sum", "recommendation_count"), ("Average", "inference_ms"), ("Maximum", "inference_ms")):
            queries.append({"Id": f"q{len(queries)}", "ReturnData": True, "MetricStat": {
                "Metric": {"Namespace": NS, "MetricName": metric, "Dimensions": dd}, "Period": 60 * minutes, "Stat": stat}})
            labels.append((i, stat, metric))
    res = cw.get_metric_data(MetricDataQueries=queries, StartTime=end - timedelta(minutes=minutes), EndTime=end)
    out = {}
    for lab, r in zip(labels, res["MetricDataResults"]):
        out[lab] = sum(r["Values"]) if lab[1] == "Sum" else (max(r["Values"]) if r["Values"] else None)
    return out


def main():
    minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    fn = os.environ.get("FN")
    if not fn:
        print("FN is not set: source day8/scripts/env.sh <your-id>"); return 2
    role, actions = role_actions(fn)
    print(f"decider role {role}: {len(actions)} actions")
    print("  " + ", ".join(actions))
    print(f"  cloudwatch:PutMetricData allowed: {'YES' if any('PutMetricData' in a or a in ('cloudwatch:*', '*') for a in actions) else 'no'}")
    cw = boto3.client("cloudwatch")
    deadline = time.time() + 180
    while True:
        metrics = cw.list_metrics(Namespace=NS, MetricName="recommendation_count")["Metrics"]
        dims = [{d["Name"]: d["Value"] for d in m["Dimensions"]} for m in metrics]
        dims.sort(key=lambda d: (len(d), d.get("model_version", ""), d["recommendation"]))
        vals = series(cw, dims, minutes) if dims else {}
        if any(vals.get((i, "Sum", "recommendation_count")) for i in range(len(dims))) or time.time() > deadline:
            break
        print("  no datapoints in the window yet: CloudWatch extracts them from the log lines within a minute or two ...")
        time.sleep(20)
    if not any(vals.get((i, "Sum", "recommendation_count")) for i in range(len(dims))):
        print(f"no datapoints in {NS} for the last {minutes} min: are inference.* lines in the logs? (lambda_logs.py | grep inference)")
        return 1
    print(f"\n{NS}, last {minutes} min (from log lines, no API call):")
    for i, d in enumerate(dims):
        n = vals[(i, "Sum", "recommendation_count")]
        if not n:
            continue
        avg, mx = vals[(i, "Average", "inference_ms")], vals[(i, "Maximum", "inference_ms")]
        label = ", ".join(f"{k}={v}" for k, v in sorted(d.items(), reverse=True))
        print(f"  recommendation_count{{{label}}} = {n:g}   inference_ms avg {avg:.0f}  max {mx:.0f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
