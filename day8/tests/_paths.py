"""Shared paths and environment for the Day 8 tests (run from anywhere). No AWS account, no network."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "day8" / "src" / "decider"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
for k, v in {"LEARNER_ID": "test", "CODE_VERSION": "abc1234", "ARCHIVE_STREAM": "accelya-m8-test-refund-archive",
             "DECISIONS_STREAM": "accelya-m8-test-refund-decisions", "DATA_BUCKET": "accelya-m8-test-refund-data-111111111111",
             "NOTIFICATIONS_TOPIC_ARN": "arn:aws:sns:us-east-1:111111111111:accelya-m8-test-refund-notifications",
             "IDEMPOTENCY_TABLE": "accelya-m8-test-refund-idempotency", "TICKET_TABLE": "accelya-m8-test-ticket-state",
             "ACCEPTED_SCHEMA_VERSIONS": "1.0", "MAX_RECEIVE_COUNT": "5",
             "INFERENCE_STREAM": "accelya-m8-test-refund-inference", "MODEL_ENDPOINT": "accelya-m8-test-refund-risk",
             "MODEL_VERSION": "refund-risk-v1", "MODEL_TIMEOUT_MS": "2000", "METRICS_NAMESPACE": "Accelya/Refunds"}.items():
    os.environ[k] = v
os.environ.setdefault("POWERTOOLS_LOG_LEVEL", "INFO")
