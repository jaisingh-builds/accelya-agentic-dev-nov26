"""Standalone unit test for the rowcount Lambda. No AWS account needed.

Run from the repo root:   python3 day1/rowcount/tests/test_rowcount.py

Checks:
  1. row_count is correct for the AI fixture file (25 data rows, header dropped)
  2. every application log line carries a correlation_id (the uploader's here)
  3. no ticket data (ticket numbers, fares) leaks into the logs
  4. airline_code is parsed from the object key (ticket_issue_AI_... -> "AI")
  5. a GetObject failure is logged at ERROR with the boundary name, not raised
"""
import io
import json
import os
import sys
from pathlib import Path

os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="test",
                  AWS_SECRET_ACCESS_KEY="test", LEARNER_ID="test")
os.environ.pop("AWS_PROFILE", None)
ROOT = Path(__file__).resolve().parents[1]          # day1/rowcount
DATA_DIR = ROOT.parents[0] / "data"                 # day1/data
sys.path.insert(0, str(ROOT / "src" / "rowcount"))

import app  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402

KEY = "raw/ticket_issue_AI_2026-11-23.csv"
DATA = (DATA_DIR / "ticket_issue_AI_2026-11-23.csv").read_bytes()


class Ctx:
    aws_request_id = "test-req-0001"
    memory_limit_in_mb = "256"


def _invoke(stub_setup):
    st = Stubber(app.s3)
    stub_setup(st)
    st.activate()
    buf, real = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        app.handler({"Records": [{"s3": {"bucket": {"name": "b"},
                     "object": {"key": KEY, "size": len(DATA)}}}]}, Ctx())
    finally:
        sys.stdout = real
        st.deactivate()
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def _happy(st):
    st.add_response("head_object", {"ContentLength": len(DATA),
                    "Metadata": {"correlation-id": "t-001"}}, {"Bucket": "b", "Key": KEY})
    st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(DATA), len(DATA))},
                    {"Bucket": "b", "Key": KEY})


def _getobject_denied(st):
    st.add_response("head_object", {"ContentLength": len(DATA),
                    "Metadata": {"correlation-id": "t-001"}}, {"Bucket": "b", "Key": KEY})
    st.add_client_error("get_object", "AccessDenied", "nope", 403,
                        expected_params={"Bucket": "b", "Key": KEY})


def main():
    lines = _invoke(_happy)
    counted = next(l for l in lines if l["message"] == "file.counted")
    err_lines = _invoke(_getobject_denied)

    checks = [
        ("row_count == 25", counted.get("row_count") == 25),
        ("correlation_id on every line", all(l.get("correlation_id") == "t-001" for l in lines)),
        ("no ticket data in logs", not any("098-" in json.dumps(l) for l in lines)),
        ("airline_code == 'AI'", counted.get("airline_code") == "AI"),
        ("GetObject failure logged at ERROR, not raised",
         any(l["level"] == "ERROR" and l["message"] == "rowcount.failed" for l in err_lines)),
    ]
    for name, ok in checks:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    failed = [n for n, ok in checks if not ok]
    print("\nALL PASS - deploy it." if not failed else f"\n{len(failed)} failing - fix the handler, then rerun.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
