"""Fixture test for the row-counter Lambda. No AWS account needed.

Run from the repo root:   python3 day1/tests/test_row_counter.py
"""
import io
import json
import os
import sys
from pathlib import Path

os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
                  LEARNER_ID="test")
os.environ.pop("AWS_PROFILE", None)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "row_counter"))

import app  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402

FIXTURES = {  # file -> expected data rows
    "ticket_issue_AI_2026-11-23.csv": 25,
    "ticket_issue_BA_2026-11-23.csv": 18,
    "ticket_issue_EK_2026-11-23.csv": 12,
}


class Ctx:
    aws_request_id = "test-req-0001"


def eventbridge_event(key):
    return {"source": "aws.s3", "detail-type": "Object Created",
            "detail": {"bucket": {"name": "b"}, "object": {"key": key}}}


def invoke(event, stub):
    st = Stubber(app.s3)
    stub(st)
    st.activate()
    buf, real = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        result = app.handler(event, Ctx())
    finally:
        sys.stdout = real
        st.deactivate()
    return result, [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def counts_fixture(name):
    data = (ROOT / "data" / name).read_bytes()
    key = f"raw/{name}"

    def stub(st):
        st.add_response("head_object", {"ContentLength": len(data), "Metadata": {"correlation-id": "t-001"}},
                        {"Bucket": "b", "Key": key})
        st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(data), len(data))},
                        {"Bucket": "b", "Key": key})
    return invoke(eventbridge_event(key), stub), data


def main():
    checks = []
    for name, expected in FIXTURES.items():
        ((_, lines), data) = counts_fixture(name)
        line = next(l for l in lines if l["message"] == "file.row_count")
        checks.append((f"{name}: row_count == {expected}", line.get("row_count") == expected))
        checks.append((f"{name}: airline_code parsed", line.get("airline_code") == name.split("_")[2]))
        checks.append((f"{name}: correlation_id + service on every line",
                       all(l.get("correlation_id") == "t-001" and l.get("service") == app.SERVICE for l in lines)))
        first_ticket = data.decode().splitlines()[1].split(",")[1]
        checks.append((f"{name}: no ticket data in logs", not any(first_ticket in json.dumps(l) for l in lines)))

    # URL-encoded key with a space, plus a quoted field containing a newline (counts as one row)
    data = b'pnr,ticket_number\r\n"ABC123","098-1\n2"\r\nDEF456,098-3\r\n\r\n'
    key = "raw/my file.csv"

    def stub(st):
        st.add_response("head_object", {"ContentLength": len(data), "Metadata": {}}, {"Bucket": "b", "Key": key})
        st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(data), len(data))},
                        {"Bucket": "b", "Key": key})
    _, lines = invoke(eventbridge_event("raw/my+file.csv"), stub)
    line = next(l for l in lines if l["message"] == "file.row_count")
    checks.append(("encoded key decoded, multi-line field = 1 row", line["key"] == key and line["row_count"] == 2))

    # Non-CSV is skipped without touching S3
    result, _ = invoke(eventbridge_event("raw/readme.txt"), lambda st: None)
    checks.append(("non-CSV skipped", result == {"counted": 0, "skipped": 1, "failed": 0}))

    # S3 AccessDenied is logged at ERROR with the boundary, then re-raised for Lambda retry
    def denied(st):
        st.add_client_error("head_object", service_error_code="AccessDenied", http_status_code=403)
    raised = False
    try:
        invoke(eventbridge_event("raw/x.csv"), denied)
    except app.ClientError:
        raised = True
    checks.append(("AccessDenied re-raised", raised))

    for name, ok in checks:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    failed = [n for n, ok in checks if not ok]
    print("\nALL PASS" if not failed else f"\n{len(failed)} failing")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
