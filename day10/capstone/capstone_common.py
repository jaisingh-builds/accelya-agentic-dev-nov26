"""Shared by capstone_flow.py and replay.py: a contract-shaped log line, one error type, an environment check.

Log lines follow docs/logging-contract.json (v1.3): one JSON object, required keys ts, level, service,
correlation_id, boundary, message; only the optional keys that file lists. Identifiers and counts, never a fare.
"""
import json
import os
import sys
import time

LEARNER = os.environ.get("L") or "local"


class FlowError(Exception):
    """A step failed at a named boundary. The code is the short reason that goes into error_code."""

    def __init__(self, boundary, code):
        super().__init__(code)
        self.boundary, self.code = boundary, code


def log(level, message, correlation_id, boundary="internal", **keys):
    print(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level,
                      "service": f"accelya-m10-{LEARNER}", "correlation_id": correlation_id,
                      "boundary": boundary, "message": message, **keys}, separators=(",", ":")), flush=True)


def need(*names):
    """Every name must be set (source day10/scripts/env.sh <id>); otherwise stop with one human line."""
    missing = [n for n in names if not os.environ.get(n) or os.environ[n] == "none"]
    if missing:
        print(f"not set: {', '.join(missing)}. Run: source day10/scripts/env.sh <your-id>", file=sys.stderr)
        raise FlowError("internal", "env_missing")
