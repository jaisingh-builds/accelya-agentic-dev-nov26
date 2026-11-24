"""Day 1 - edge-case tests for the ingest Lambda's CSV row count. No AWS account needed.

Run from the repo root:   python3 day1/tests/test_row_count.py

Covers what test_ingest.py doesn't: other airline fixtures, quoted line breaks, blank lines,
malformed rows, empty files, non-CSV keys, S3 read errors and non-UTF-8 files - plus the
logging contract (required fields, no ticket data) on every one of them.
"""
import io
import json
import os
import sys
from pathlib import Path

os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="test", AWS_SECRET_ACCESS_KEY="test",
                  LEARNER_ID="test", PROBE_ROLE_ARN="")
os.environ.pop("AWS_PROFILE", None)
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "ingest"))

import app  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402

HEADER = b"pnr,ticket_number,airline_code,fare_class,od_pair,issue_date,fare_amount,currency,agency_iata\n"
REQUIRED = ("level", "service", "correlation_id", "message")


class Ctx:
    aws_request_id = "test-req-0002"
    memory_limit_in_mb = "256"


def invoke(key, data=None, get_error=None):
    """Run the handler for one S3 record. Returns (log_lines, result, raised_exception)."""
    st = Stubber(app.s3)
    if key.lower().endswith(".csv"):
        size = len(data) if data is not None else 0
        st.add_response("head_object", {"ContentLength": size, "Metadata": {"correlation-id": "t-002"}},
                        {"Bucket": "b", "Key": key})
        if get_error:
            st.add_client_error("get_object", service_error_code=get_error, http_status_code=403,
                                expected_params={"Bucket": "b", "Key": key})
        else:
            st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(data), len(data))},
                            {"Bucket": "b", "Key": key})
    st.activate()
    buf, real = io.StringIO(), sys.stdout
    sys.stdout, result, raised = buf, None, None
    try:
        result = app.handler({"Records": [{"s3": {"bucket": {"name": "b"}, "object": {"key": key}}}]}, Ctx())
    except Exception as e:  # noqa: BLE001 - the test inspects what was raised
        raised = e
    finally:
        sys.stdout = real
        st.deactivate()
    st.assert_no_pending_responses()
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()], result, raised


def msg(lines, message):
    return next((line for line in lines if line["message"] == message), {})


def fixture(name):
    return (ROOT / "data" / name).read_bytes()


def main():
    checks, all_lines = [], []

    def check(name, ok):
        checks.append((name, bool(ok)))

    lines, _, _ = invoke("raw/ticket_issue_BA_2026-11-23.csv", fixture("ticket_issue_BA_2026-11-23.csv"))
    all_lines += lines
    check("BA fixture: record_count == 18, airline_code == 'BA'",
          msg(lines, "file.received").get("record_count") == 18
          and msg(lines, "file.received").get("airline_code") == "BA")

    lines, _, _ = invoke("raw/ticket_issue_EK_2026-11-23.csv", fixture("ticket_issue_EK_2026-11-23.csv"))
    all_lines += lines
    check("EK fixture: record_count == 12", msg(lines, "file.received").get("record_count") == 12)

    quoted = HEADER + (b'P1,098-1,AI,Y,DEL-BOM,2026-11-23,10.00,INR,"12345678"\n'
                       b'P2,098-2,AI,Y,DEL-BOM,2026-11-23,11.00,INR,"line one\nline two"\n')
    lines, _, _ = invoke("raw/ticket_issue_AI_2026-11-24.csv", quoted)
    all_lines += lines
    check("quoted line break inside a field counts as one record (2, not 3)",
          msg(lines, "file.received").get("record_count") == 2)

    blanks = HEADER + b"P1,098-1,AI,Y,DEL-BOM,2026-11-23,10.00,INR,12345678\r\n\r\n\n" \
                      b"P2,098-2,AI,Y,DEL-BOM\n"
    lines, _, _ = invoke("raw/ticket_issue_AI_2026-11-25.csv", blanks)
    all_lines += lines
    rec = msg(lines, "file.received")
    check("blank lines ignored, short row counted and flagged malformed",
          rec.get("record_count") == 2 and rec.get("malformed_record_count") == 1
          and msg(lines, "file.malformed_records").get("level") == "WARNING")

    lines, _, _ = invoke("raw/ticket_issue_AI_2026-11-26.csv", b"\xef\xbb\xbf" + HEADER)
    all_lines += lines
    check("header-only file with BOM: record_count == 0 + WARNING file.no_records",
          msg(lines, "file.received").get("record_count") == 0
          and msg(lines, "file.received").get("column_count") == 9
          and msg(lines, "file.no_records").get("level") == "WARNING")

    lines, _, _ = invoke("raw/ticket_issue_AI_2026-11-27.csv", b"")
    all_lines += lines
    check("empty object: record_count == 0, no exception", msg(lines, "file.received").get("record_count") == 0)

    lines, result, _ = invoke("raw/readme.txt")
    all_lines += lines
    check("non-.csv key skipped without reading S3",
          msg(lines, "file.skipped").get("level") == "INFO" and result["skipped"] == 1)

    lines, _, raised = invoke("raw/ticket_issue_AI_2026-11-28.csv", get_error="AccessDenied")
    all_lines += lines
    failed = msg(lines, "file.read_failed")
    check("S3 AccessDenied: ERROR file.read_failed with boundary, then re-raised for retry",
          failed.get("level") == "ERROR" and failed.get("boundary") == "lambda->s3"
          and failed.get("error_code") == "AccessDenied" and isinstance(raised, ClientError))

    lines, result, raised = invoke("raw/ticket_issue_AI_2026-11-29.csv",
                                   HEADER + b"P1,098-1234567890,AI,Y,DEL-BOM,2026-11-23,\xff\xfe,INR,1\n")
    all_lines += lines
    bad = msg(lines, "file.unparseable")
    check("non-UTF-8 file: ERROR file.unparseable, not re-raised",
          bad.get("level") == "ERROR" and bad.get("error_type") == "UnicodeDecodeError"
          and raised is None and result["unparseable"] == 1)

    check("every log line has level, service, correlation_id, message",
          all_lines and all(all(line.get(f) for f in REQUIRED) for line in all_lines))
    check("no ticket numbers, PNRs or fares in any log line",
          not any(s in json.dumps(all_lines) for s in ("098-", "P1", "P2", "10.00", "line one")))

    for name, ok in checks:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    failed_names = [n for n, ok in checks if not ok]
    print(f"\nALL {len(checks)} PASS." if not failed_names else f"\n{len(failed_names)} failing.")
    sys.exit(1 if failed_names else 0)


if __name__ == "__main__":
    main()
