"""Fixture tests for the row-count Lambda. No AWS account needed.

Run from the repo root:   python -m unittest day1/rowcount/tests/test_rowcount.py -v
"""
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

os.environ.update(AWS_DEFAULT_REGION="us-east-1", AWS_ACCESS_KEY_ID="test",
                  AWS_SECRET_ACCESS_KEY="test", LEARNER_ID="test")
os.environ.pop("AWS_PROFILE", None)
HERE = Path(__file__).resolve().parent
DATA_DIR = HERE.parents[1] / "data"
sys.path.insert(0, str(HERE.parent / "src"))

import app  # noqa: E402
from botocore.response import StreamingBody  # noqa: E402
from botocore.stub import Stubber  # noqa: E402
from botocore.exceptions import ClientError  # noqa: E402

BUCKET = "b"


class Ctx:
    aws_request_id = "test-req-0001"


def _event(key):
    return {"Records": [{"s3": {"bucket": {"name": BUCKET}, "object": {"key": key}}}]}


def _invoke(key, body=None, metadata=None, error_code=None):
    """Run the handler against a stubbed S3; return (result, log_lines)."""
    st = Stubber(app.s3)
    if error_code:
        st.add_client_error("get_object", service_error_code=error_code, http_status_code=403,
                            expected_params={"Bucket": BUCKET, "Key": key})
    elif body is not None:
        st.add_response("get_object",
                        {"Body": StreamingBody(io.BytesIO(body), len(body)),
                         "ContentLength": len(body), "Metadata": metadata or {}},
                        {"Bucket": BUCKET, "Key": key})
    buf = io.StringIO()
    with st, redirect_stdout(buf):
        result = app.handler(_event(key), Ctx())
        st.assert_no_pending_responses()
    return result, [json.loads(l) for l in buf.getvalue().splitlines() if l.strip()]


class RowCountTests(unittest.TestCase):

    def test_fixture_files_counted(self):
        for airline, expected in (("AI", 25), ("BA", 18), ("EK", 12)):
            name = f"ticket_issue_{airline}_2026-11-23.csv"
            data = (DATA_DIR / name).read_bytes()
            with self.subTest(airline=airline):
                result, lines = _invoke(f"raw/{name}", data, {"correlation-id": "t-001"})
                counted = next(l for l in lines if l["message"] == "file.counted")
                self.assertEqual(counted["record_count"], expected)
                self.assertEqual(counted["malformed_count"], 0)
                self.assertEqual(result["total_rows"], expected)

    def test_every_line_has_required_fields(self):
        data = (DATA_DIR / "ticket_issue_AI_2026-11-23.csv").read_bytes()
        _, lines = _invoke("raw/ticket_issue_AI_2026-11-23.csv", data, {"correlation-id": "t-001"})
        for l in lines:
            for field in ("level", "service", "correlation_id", "message"):
                self.assertIn(field, l)
            self.assertEqual(l["correlation_id"], "t-001")

    def test_no_ticket_data_in_logs(self):
        data = (DATA_DIR / "ticket_issue_AI_2026-11-23.csv").read_bytes()
        _, lines = _invoke("raw/ticket_issue_AI_2026-11-23.csv", data)
        dumped = json.dumps(lines)
        for leak in ("098-", "786DVP", "19147.77", "DEL-JFK"):
            self.assertNotIn(leak, dumped)

    def test_correlation_id_minted_when_absent(self):
        _, lines = _invoke("raw/x.csv", b"pnr,fare_class\nABC123,Y\n")
        self.assertTrue(lines[0]["correlation_id"].startswith("rc-"))

    def test_quoted_newline_blank_lines_and_bom(self):
        body = '﻿pnr,od_pair\n"AB12CD","DEL-\nJFK"\n\n\nEF34GH,LHR-DXB\n'.encode("utf-8")
        _, lines = _invoke("raw/q.csv", body)
        self.assertEqual(lines[-1]["record_count"], 2)

    def test_malformed_rows_counted(self):
        _, lines = _invoke("raw/m.csv", b"pnr,fare_class\nAB12CD,Y\nEF34GH\n")
        self.assertEqual(lines[-1]["record_count"], 2)
        self.assertEqual(lines[-1]["malformed_count"], 1)

    def test_empty_and_header_only(self):
        for body in (b"", b"pnr,fare_class\n"):
            with self.subTest(body=body):
                _, lines = _invoke("raw/e.csv", body)
                self.assertEqual(lines[-1]["record_count"], 0)

    def test_bad_encoding_logged_not_raised(self):
        result, lines = _invoke("raw/bad.csv", b"pnr\n\xff\xfe\xfa\n")
        self.assertEqual(lines[-1]["level"], "ERROR")
        self.assertEqual(lines[-1]["message"], "file.unparseable")
        self.assertEqual(result["files_skipped_or_failed"], 1)

    def test_s3_error_logged_and_reraised(self):
        buf = io.StringIO()
        st = Stubber(app.s3)
        st.add_client_error("get_object", service_error_code="AccessDenied", http_status_code=403)
        with st, redirect_stdout(buf), self.assertRaises(ClientError):
            app.handler(_event("raw/denied.csv"), Ctx())
        line = json.loads(buf.getvalue().splitlines()[-1])
        self.assertEqual(line["level"], "ERROR")
        self.assertEqual(line["boundary"], "lambda->s3")
        self.assertEqual(line["error_code"], "AccessDenied")

    def test_non_raw_or_non_csv_skipped_without_s3_call(self):
        for key in ("validated/x.csv", "raw/x.json"):
            with self.subTest(key=key):
                result, lines = _invoke(key)
                self.assertEqual(lines[0]["message"], "file.skipped")
                self.assertEqual(result["files_counted"], 0)

    def test_url_encoded_key(self):
        st_key = "raw/ticket issue.csv"
        st = Stubber(app.s3)
        body = b"pnr\nAB12CD\n"
        st.add_response("get_object", {"Body": StreamingBody(io.BytesIO(body), len(body)),
                                       "ContentLength": len(body)},
                        {"Bucket": BUCKET, "Key": st_key})
        buf = io.StringIO()
        with st, redirect_stdout(buf):
            app.handler(_event("raw/ticket+issue.csv"), Ctx())
        self.assertEqual(json.loads(buf.getvalue().splitlines()[-1])["key"], st_key)


if __name__ == "__main__":
    unittest.main()
