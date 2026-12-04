"""Contract v1.3: the per-recommendation metric, emitted FROM THE LOG LINE with CloudWatch Embedded Metric Format (EMF).
No PutMetricData call, no metrics client, no extra permission: CloudWatch Logs reads the "_aws" block of the line
and creates the metric. The function's role has NO cloudwatch:PutMetricData, and the metric still appears.

metric_fields(recommendation, model_version, inference_ms, namespace, ts_ms) -> dict
  The extra keys for ONE inference.scored or inference.failed log line (the caller adds event_id etc.):
    "recommendation":       recommendation                              (a dimension)
    "model_version":        model_version                               (a dimension)
    "inference_ms":         round(inference_ms, 1)                      (metric, Milliseconds)
    "recommendation_count": 1                                           (metric, Count)
    "_aws": {"Timestamp": ts_ms,
             "CloudWatchMetrics": [{"Namespace": namespace,
                                    "Dimensions": [["recommendation"], ["model_version", "recommendation"]],
                                    "Metrics": [{"Name": "recommendation_count", "Unit": "Count"},
                                                {"Name": "inference_ms", "Unit": "Milliseconds"}]}]}
  Two dimension sets: per class (the dashboard and the alarm), and per class per model version (so a change in the
  mix after a model deployment is attributable to that version). Never event_id, pnr or correlation_id as a
  dimension: every distinct value would create a new metric, billed monthly. check_logs.py rejects it.
"""

DIMENSIONS = [["recommendation"], ["model_version", "recommendation"]]
METRICS = [{"Name": "recommendation_count", "Unit": "Count"}, {"Name": "inference_ms", "Unit": "Milliseconds"}]


def metric_fields(recommendation, model_version, inference_ms, namespace, ts_ms):
    return {"recommendation": recommendation, "model_version": model_version,
            "inference_ms": round(inference_ms, 1), "recommendation_count": 1,
            "_aws": {"Timestamp": int(ts_ms),
                     "CloudWatchMetrics": [{"Namespace": namespace,
                                            "Dimensions": [list(d) for d in DIMENSIONS],
                                            "Metrics": [dict(m) for m in METRICS]}]}}
