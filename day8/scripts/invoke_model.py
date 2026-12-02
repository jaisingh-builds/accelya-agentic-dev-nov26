#!/usr/bin/env python3
"""Call YOUR refund-risk endpoint directly: what the decider does in step 5e, by hand (Lab 2, and before a run).

    python3 day8/scripts/invoke_model.py            # 3 calls in a row: the first may be a cold start
    python3 day8/scripts/invoke_model.py --warm     # 5 calls in parallel, twice: wakes up to 5 instances before a run
    python3 day8/scripts/invoke_model.py --leak     # send a passenger name with the features: the endpoint refuses it
Uses the same 4 features as the decider (day8/model/MODEL_CARD.md) for one sample cancellation: a BUSINESS refund at
90 % of the threshold, cancelled 6 hours before the departure day. A long timeout here (60 s), unlike the decider's.
"""
import concurrent.futures
import json
import math
import os
import sys
import time

import boto3
from botocore.config import Config

SAMPLE = {"amount_ratio": 0.9, "log_hours": round(math.log1p(6), 4), "family_business": 1, "family_saver": 0}


def call(client, ep, body):
    t = time.monotonic()
    try:
        r = client.invoke_endpoint(EndpointName=ep, ContentType="application/json", Accept="application/json", Body=body)
        return round((time.monotonic() - t) * 1000), json.loads(r["Body"].read()), None
    except Exception as e:                                  # noqa: BLE001 - shown to the learner, not handled
        code = getattr(e, "response", {}).get("Error", {}).get("Code", "")
        return round((time.monotonic() - t) * 1000), None, f"{type(e).__name__} {code}".strip()


def main():
    ep = os.environ.get("EP")
    if not ep or ep == "none":
        print("EP is not set or 'none': deploy with ModelVersion=<version> (Lab 2), then source day8/scripts/env.sh <id>")
        return 2
    client = boto3.client("sagemaker-runtime", config=Config(read_timeout=60, retries={"total_max_attempts": 1, "mode": "standard"}))
    body = json.dumps({"features": SAMPLE})
    if "--leak" in sys.argv:
        ms, out, err = call(client, ep, json.dumps({"features": dict(SAMPLE, passenger_name="Synthetic Passenger")}))
        note = "  <- refused: only the model's four features are accepted" if err and "ModelError" in err else ""
        print(f"  {ms:>5} ms  {err or out}{note}")
        return 0
    if "--warm" in sys.argv:
        for rnd in (1, 2):
            with concurrent.futures.ThreadPoolExecutor(5) as pool:
                res = list(pool.map(lambda _: call(client, ep, body), range(5)))
            print(f"  round {rnd}: " + "  ".join(f"{ms} ms" + (f" ({err})" if err else "") for ms, _, err in res))
        print("warm: up to 5 instances ready for the next few minutes")
        return 0
    print(f"endpoint {ep}  features {SAMPLE}")
    for i in (1, 2, 3):
        ms, out, err = call(client, ep, body)
        print(f"  call {i}: {ms:>5} ms  {err or out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
