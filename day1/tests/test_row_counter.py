"""Day 1 - fixture test for the row-counter Lambda. No AWS account needed.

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
from botocore.exceptions import ClientError  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402

KEY = "landing/ticket_issue_AI_2026-11-23.csv"
DATA = (ROOT / "data" / "ticket_issue_AI_2026-11-23.csv").read_bytes()
HEADER = b"pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata\n"


class Ctx:
    aws_request_id = "test-req-0001"


def run(body, key=KEY, metadata=None, head_error=None):
    """Invoke the handler against stubbed S3. Returns (log lines, result or raised exception)."""
    st = Stubber(app.s3)
    if head_error:
        st.add_client_error("head_object", service_error_code=head_error, http_status_code=404)
    else:
        st.add_response("head_object", {"ContentLength": len(body), "Metadata": metadata or {}},
                        {"Bucket": "b", "Key": key})
        st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(body), len(body))}, {"Bucket": "b", "Key": key})
    st.activate()
    buf, real = io.StringIO(), sys.stdout
    sys.stdout = buf
    try:
        result = app.handler({"Records": [{"s3": {"bucket": {"name": "b"}, "object": {"key": key, "size": len(body)}}}]},
                             Ctx())
    except ClientError as e:
        result = e
    finally:
        sys.stdout = real
        st.deactivate()
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()], result


def by_message(lines, message):
    return next((l for l in lines if l["message"] == message), {})


def main():
    fixture, fixture_result = run(DATA, metadata={"correlation-id": "t-001"})
    counted = by_message(fixture, "file.rows_counted")
    minted, _ = run(DATA)
    quoted, _ = run(HEADER + b'AB12CD,098-1,AI,Y,"DEL-\nJFK",2026-11-23,10.00,INR,12345678\n\n\n')
    bad_header, bad_header_result = run(b"a,b,c\n1,2,3\n")
    bad_row, _ = run(HEADER + b"AB12CD,098-1,AI\n")
    missing, missing_result = run(b"", head_error="404")

    checks = [
        ("record_count == 25 for the AI fixture", counted.get("record_count") == 25),
        ("airline_code == 'AI' parsed from the key", counted.get("airline_code") == "AI"),
        ("uploader correlation_id on every line", all(l.get("correlation_id") == "t-001" for l in fixture)),
        ("correlation_id minted when metadata is missing",
         by_message(minted, "file.rows_counted").get("correlation_id", "").startswith("m1-test-req")),
        ("every line has level, service, correlation_id, message",
         all({"level", "service", "correlation_id", "message"} <= l.keys()
             for l in fixture + minted + quoted + bad_header + bad_row + missing)),
        ("quoted newline counts as one row; blank lines ignored",
         by_message(quoted, "file.rows_counted").get("record_count") == 1),
        ("wrong header -> ERROR file.malformed, not retried",
         by_message(bad_header, "file.malformed").get("level") == "ERROR"
         and bad_header_result == {"files_counted": 0, "files_malformed": 1}),
        ("wrong column count -> ERROR file.malformed", by_message(bad_row, "file.malformed").get("level") == "ERROR"),
        ("S3 read failure -> ERROR file.read_failed and re-raised for retry",
         by_message(missing, "file.read_failed").get("error_code") == "404" and isinstance(missing_result, ClientError)),
        ("no ticket data in logs", not any("098-" in json.dumps(l) or "19147.77" in json.dumps(l) for l in fixture)),
        ("handler result", fixture_result == {"files_counted": 1, "files_malformed": 0}),
    ]
    for name, ok in checks:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    failed = [n for n, ok in checks if not ok]
    print("\nALL PASS" if not failed else f"\n{len(failed)} failing")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
