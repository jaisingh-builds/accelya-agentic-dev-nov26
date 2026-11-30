#!/usr/bin/env python3
"""Wait until YOUR schema is the live API model, before publishing.

API Gateway serves a deployment snapshot. After a redeploy the stage can keep answering with the old
model for a short while, so a bad event would still get HTTP 200. This posts an empty object '{}':
  400 -> your schema is live (it has required fields)
  500 -> still the old model: '{}' has no pnr, so SQS refuses the empty MessageGroupId. Nothing is queued.

Usage (from the repo root, after `source day6/scripts/env.sh <your-id>`):
    python3 day6/scripts/wait_api_model.py          # "API model live after N s"
"""
import os
import sys
import time
import urllib.error
import urllib.request

LIMIT_S = 120


def status(api, key):
    req = urllib.request.Request(api, data=b"{}", method="POST",
                                 headers={"Content-Type": "application/json", "x-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def main():
    api, key = os.environ.get("API"), os.environ.get("KEY")
    if not api or not key:
        print("API and KEY are not set: source day6/scripts/env.sh <your-id>"); return 2
    start = time.time()
    while True:
        code = status(api, key)
        waited = int(time.time() - start)
        if code == 400:
            print(f"API model live after {waited} s ('{{}}' -> HTTP 400)"); return 0
        if code == 403:
            print("HTTP 403: KEY is stale. source day6/scripts/env.sh <your-id> again"); return 1
        if waited >= LIMIT_S:
            print(f"still HTTP {code} after {waited} s: did render_template.py run before sam build? "
                  "Does your schema have 'required'?"); return 1
        time.sleep(5)


if __name__ == "__main__":
    sys.exit(main())
