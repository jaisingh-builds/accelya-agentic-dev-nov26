"""Shared paths and environment for the Day 7 tests (run from anywhere). No AWS account, no network."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "day7" / "src" / "decider"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
for k, v in {"LEARNER_ID": "test", "CODE_VERSION": "abc1234", "ARCHIVE_STREAM": "accelya-m7-test-refund-archive",
             "DECISIONS_STREAM": "accelya-m7-test-refund-decisions", "DATA_BUCKET": "accelya-m7-test-refund-data-111111111111",
             "NOTIFICATIONS_TOPIC_ARN": "arn:aws:sns:us-east-1:111111111111:accelya-m7-test-refund-notifications",
             "IDEMPOTENCY_TABLE": "accelya-m7-test-refund-idempotency", "TICKET_TABLE": "accelya-m7-test-ticket-state",
             "ACCEPTED_SCHEMA_VERSIONS": "1.0", "MAX_RECEIVE_COUNT": "5"}.items():
    os.environ[k] = v
os.environ.setdefault("POWERTOOLS_LOG_LEVEL", "INFO")
