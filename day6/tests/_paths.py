"""Shared paths and environment for the Day 6 tests (run from anywhere)."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "day6" / "src" / "consumer"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("AWS_DEFAULT_REGION", "us-east-1")
os.environ["LEARNER_ID"] = "test"
os.environ["ARCHIVE_STREAM"] = "accelya-m6-test-refund-archive"
os.environ["ACCEPTED_SCHEMA_VERSIONS"] = "1.0"
os.environ.setdefault("POWERTOOLS_LOG_LEVEL", "INFO")
