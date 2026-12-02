"""SageMaker inference handler for refund-risk (runs inside the AWS scikit-learn serving container).

The container calls: model_fn once per cold start, then input_fn -> predict_fn -> output_fn per request.
Request  (application/json): {"features": {"amount_ratio": 0.42, "log_hours": 4.1, "family_business": 1, "family_saver": 0}}
Response (application/json): {"model_version": "refund-risk-v1", "score": 0.183274}
Only the model's features are accepted: an unknown key (a name, an email, the whole event) is refused with an error,
so a caller can't leak a payload into the endpoint by accident. No scikit-learn at runtime: the model is JSON.
"""
import json
import math
import os


def model_fn(model_dir):
    with open(os.path.join(model_dir, "model.json")) as f:
        return json.load(f)


def input_fn(request_body, content_type="application/json"):
    if content_type != "application/json":
        raise ValueError(f"unsupported content type {content_type}")
    body = json.loads(request_body)
    if not isinstance(body, dict) or not isinstance(body.get("features"), dict) or set(body) != {"features"}:
        raise ValueError('expected {"features": {...}}')
    return body["features"]


def predict_fn(features, model):
    names = model["features"]
    if set(features) != set(names):
        raise ValueError(f"features must be exactly {names}")
    values = []
    for n in names:
        v = features[n]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f"feature {n} must be a finite number")
        values.append(float(v))
    z = model["intercept"] + sum(c * v for c, v in zip(model["coef"], values))
    return {"model_version": model["model_version"], "score": round(1 / (1 + math.exp(-z)), 6)}


def output_fn(prediction, accept="application/json"):
    return json.dumps(prediction), "application/json"
