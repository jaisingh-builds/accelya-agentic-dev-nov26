"""Static checks of day9/template.yaml: the dashboard (6 views) and the alarms (4). No AWS account needed.

Used by day9/tests/run_tests.py. Reads the template with the CloudFormation short tags (!Sub, !Ref, !GetAtt ...)
tolerated, takes the dashboard body out of its !Sub string, and checks WHAT is on it, not how it looks:
widget order, size and titles are yours.
"""
import json
import re
from pathlib import Path

import yaml

TEMPLATE = Path(__file__).resolve().parents[1] / "template.yaml"


class _Loader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        v = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        v = loader.construct_sequence(node, deep=True)
    else:
        v = loader.construct_mapping(node, deep=True)
    return {"Fn::" + suffix if suffix not in ("Ref",) else "Ref": v}


_Loader.add_multi_constructor("!", _tag)


def load(path=TEMPLATE):
    return yaml.load(Path(path).read_text(), Loader=_Loader)


def flat(x):
    """Every string inside x (nested lists/dicts, !Sub strings included), as one list."""
    if isinstance(x, str):
        return [x]
    if isinstance(x, dict):
        return [s for v in x.values() for s in flat(v)] + [k for k in x.keys() if isinstance(k, str)]
    if isinstance(x, list):
        return [s for v in x for s in flat(v)]
    return [str(x)]


def has(strings, *needles):
    return all(any(n in s for s in strings) for n in needles)


def dashboard_widgets(tpl):
    """-> (widgets, problem). The body is a !Sub string: ${...} become X so it parses as JSON."""
    dashes = [r for r in tpl.get("Resources", {}).values() if r.get("Type") == "AWS::CloudWatch::Dashboard"]
    if len(dashes) != 1:
        return [], f"expected one AWS::CloudWatch::Dashboard, found {len(dashes)}"
    body = dashes[0].get("Properties", {}).get("DashboardBody")
    if isinstance(body, dict):
        body = body.get("Fn::Sub")
        body = body[0] if isinstance(body, list) else body
    if not isinstance(body, str):
        return [], "DashboardBody must be a string (use !Sub |)"
    try:
        doc = json.loads(re.sub(r"\$\{[^}]+\}", "X", body))
    except json.JSONDecodeError as e:
        return [], f"DashboardBody is not valid JSON: line {e.lineno} col {e.colno}: {e.msg}"
    return doc.get("widgets", []), None


def _metric_widgets(widgets):
    return [flat(w.get("properties", {}).get("metrics", [])) for w in widgets if w.get("type") == "metric"]


DASHBOARD_CHECKS = [
    ("batch view: AWS/Lambda Errors, Throttles and AsyncEventsDropped of accelya-m4-<id>-processor",
     lambda ws: any(has(m, "AWS/Lambda", "-processor", "Errors", "Throttles", "AsyncEventsDropped") for m in _metric_widgets(ws))),
    ("container view: AWS/Events TriggeredRules of the task-failed rule",
     lambda ws: any(has(m, "AWS/Events", "TriggeredRules", "-task-failed") for m in _metric_widgets(ws))),
    ("queue view: refund-events oldest-message age AND the DLQ depth",
     lambda ws: any(has(m, "AWS/SQS", "ApproximateAgeOfOldestMessage", "refund-events.fifo", "refund-events-dlq.fifo")
                    for m in _metric_widgets(ws))),
    ("decider view: AWS/Lambda Errors and Throttles of accelya-m8-<id>-refund-decider",
     lambda ws: any(has(m, "AWS/Lambda", "-refund-decider", "Errors", "Throttles") for m in _metric_widgets(ws))),
    ("model view: Accelya/Refunds recommendation_count incl. no_model, AND AWS/SageMaker of the endpoint",
     lambda ws: any(has(m, "Accelya/Refunds", "recommendation_count", "no_model") for m in _metric_widgets(ws))
                and any(has(m, "AWS/SageMaker", "-refund-risk") for m in _metric_widgets(ws))),
    ("logs view: one log widget whose query reads the m4, m5 AND m8 log groups",
     lambda ws: any(w.get("type") == "log" and
                    has([w.get("properties", {}).get("query", "")], "accelya-m4-", "accelya-m5-", "accelya-m8-")
                    for w in ws)),
]


def check_dashboard(tpl):
    widgets, problem = dashboard_widgets(tpl)
    if problem:
        return [(name, False, problem) for name, _ in DASHBOARD_CHECKS]
    return [(name, bool(fn(widgets)), "") for name, fn in DASHBOARD_CHECKS]


def _alarm_name(props):
    n = props.get("AlarmName", "")
    if isinstance(n, dict):
        n = n.get("Fn::Sub", "")
        n = n[0] if isinstance(n, list) else n
    return n if isinstance(n, str) else ""


ALARM_CHECKS = [
    ("inference-error-rate", "metric math: no_model divided by the total of the four classes",
     lambda s, p: has(s, "Accelya/Refunds", "recommendation_count", "no_model")
                  and any("/" in str(m.get("Expression", "")) for m in p.get("Metrics", []))),
    ("container-task-failed", "AWS/Events TriggeredRules, RuleName = the task-failed rule",
     lambda s, p: has(s, "AWS/Events", "TriggeredRules", "RuleName")),
    ("decider-errors", "Errors AND Throttles of the refund-decider",
     lambda s, p: has(s, "AWS/Lambda", "Errors", "Throttles", "-refund-decider")),
    ("batch-failures", "Errors, Throttles AND AsyncEventsDropped of the m4 processor",
     lambda s, p: has(s, "AWS/Lambda", "Errors", "Throttles", "AsyncEventsDropped", "-processor")),
]


def check_alarms(tpl):
    alarms = {_alarm_name(r.get("Properties", {})): r.get("Properties", {})
              for r in tpl.get("Resources", {}).values() if r.get("Type") == "AWS::CloudWatch::Alarm"}
    out = []
    for suffix, what, fn in ALARM_CHECKS:
        props = next((p for n, p in alarms.items() if n.endswith("-" + suffix) and "accelya-m9-" in n), None)
        if props is None:
            out.append((suffix, False, f"no alarm named accelya-m9-${{LearnerId}}-{suffix}")); continue
        s = flat(props)
        missing = []
        if not fn(s, props):
            missing.append(what)
        for key in ("AlarmActions", "OKActions"):
            if not has(flat(props.get(key, [])), "-ops-alerts"):
                missing.append(f"{key} -> the ops-alerts topic")
        if "TreatMissingData" not in props:
            missing.append("an explicit TreatMissingData")
        if "runbook" not in str(props.get("AlarmDescription", "")).lower():
            missing.append("a 'Runbook -' line in AlarmDescription")
        out.append((suffix, not missing, "; ".join(missing)))
    return out
