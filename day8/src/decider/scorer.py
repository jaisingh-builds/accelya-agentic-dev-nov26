"""Step 5e, Module 8: call the refund-risk model on SageMaker Serverless Inference. Provided, not a lab task.

Scorer.score(features, remaining_ms=None) -> Score(score, model_version, inference_ms)   or raises ModelUnavailable

One InvokeEndpoint call, bounded in time: connect timeout 1 s, read timeout MODEL_TIMEOUT_MS, NO retries.
The time budget is the design (reference doc hop 5): at most ONE model call per record (the handler reuses the
score if a commit conflict sends the record round its loop again), so a batch of 5 is 5 x (1 s + read timeout)
= 15 s, inside the function timeout (30 s), which is itself at most a sixth of the visibility timeout (180 s).
And a guard for everything the sum doesn't see: if the function has less than (1 s + read timeout + 5 s reserve)
left, the model is NOT called (error_code deadline): the 5 s are kept for committing and emitting the fallback.
A retry here would spend the budget twice; the fallback (MANUAL_REVIEW R-NOMODEL) is the safe answer instead.

Every way the model can be missing becomes ModelUnavailable with a classification (error_code) for the logs:
  not_deployed      no endpoint configured yet (MODEL_ENDPOINT is empty: before Lab 2)
  deadline          not enough function time left to call the model AND commit the fallback (not called)
  timeout           connect or read timeout (a cold endpoint, or a slow one)
  not_ready         ModelNotReadyException: a serverless endpoint still provisioning capacity (cold)
  throttled         the endpoint is at its MaxConcurrency
  endpoint_error    any other error answer: ModelError = the serving container itself returned an error (a bug in
                    inference.py, a refused input, or a container that failed to answer); endpoint missing
  unreachable       no answer at all (DNS, network)
  bad_response      the answer isn't {"model_version": str, "score": a finite number in [0, 1]}: a negative, > 1,
                    NaN or infinite score is never put into a band
  version_mismatch  the endpoint answered with a different model_version from the pinned one
A version mismatch is treated like a missing model on purpose: a decision must say exactly which model made it.
"""
import json
import time
from dataclasses import dataclass

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, ConnectTimeoutError, ReadTimeoutError

import math

CODES = {"ThrottlingException": "throttled", "ModelNotReadyException": "not_ready"}
RESERVE_MS = 5000          # kept for 5f-5h after a fallback: commit, emit, mark


@dataclass(frozen=True)
class Score:
    score: float
    model_version: str
    inference_ms: float


class ModelUnavailable(Exception):
    def __init__(self, code, error_type, inference_ms):
        super().__init__(code)
        self.code, self.error_type, self.inference_ms = code, error_type, inference_ms


def client_config(timeout_ms):
    return Config(connect_timeout=1, read_timeout=timeout_ms / 1000,
                  retries={"total_max_attempts": 1, "mode": "standard"})


class Scorer:
    def __init__(self, client, endpoint, model_version, timeout_ms=2000):
        self.client, self.endpoint, self.model_version = client, endpoint, model_version
        self.call_budget_ms = 1000 + timeout_ms             # connect + read, the most one call can take

    def score(self, features, remaining_ms=None):
        started = time.monotonic()

        def unavailable(code, error_type):
            return ModelUnavailable(code, error_type, round((time.monotonic() - started) * 1000, 1))

        if not self.endpoint:
            raise unavailable("not_deployed", "ModelNotDeployed")
        if remaining_ms is not None and remaining_ms < self.call_budget_ms + RESERVE_MS:
            raise unavailable("deadline", "DeadlineNear")
        try:
            resp = self.client.invoke_endpoint(EndpointName=self.endpoint, ContentType="application/json",
                                               Accept="application/json", Body=json.dumps({"features": features}))
            body = json.loads(resp["Body"].read())
        except (ConnectTimeoutError, ReadTimeoutError) as e:
            raise unavailable("timeout", type(e).__name__) from None
        except ClientError as e:
            raise unavailable(CODES.get(e.response.get("Error", {}).get("Code"), "endpoint_error"),
                              type(e).__name__) from None
        except BotoCoreError as e:
            raise unavailable("unreachable", type(e).__name__) from None
        except ValueError as e:
            raise unavailable("bad_response", type(e).__name__) from None
        took = round((time.monotonic() - started) * 1000, 1)
        score = body.get("score") if isinstance(body, dict) else None
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1 \
                or not isinstance(body.get("model_version"), str):
            raise ModelUnavailable("bad_response", "BadModelResponse", took)
        if body["model_version"] != self.model_version:
            raise ModelUnavailable("version_mismatch", "ModelVersionMismatch", took)
        return Score(float(score), body["model_version"], took)
