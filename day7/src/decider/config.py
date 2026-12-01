"""All configuration comes from the environment (set in day7/template.yaml). Nothing is hard-coded elsewhere."""
import os
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Config:
    learner_id: str
    service: str
    code_version: str             # git commit of the deployed code: on every log line (contract v1.2) and decision record
    archive_stream: str
    decisions_stream: str
    topic_arn: str
    bucket: str
    idempotency_table: str
    ticket_table: str
    accepted_versions: tuple      # schema_version values this decider processes, e.g. ("1.0", "1.1")
    max_receive: int              # the queue's maxReceiveCount: the attempt that equals it is the last one
    schema_path: Path
    ref_dir: Path


def _need(env, name):
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(f"{name} is not set")
    return value


def load_config(env=None):
    env = os.environ if env is None else env
    learner = _need(env, "LEARNER_ID")
    return Config(
        learner_id=learner,
        service=env.get("SERVICE_NAME", f"accelya-m7-{learner}-refund-decider"),
        code_version=env.get("CODE_VERSION", "local").strip() or "local",
        archive_stream=_need(env, "ARCHIVE_STREAM"),
        decisions_stream=_need(env, "DECISIONS_STREAM"),
        topic_arn=_need(env, "NOTIFICATIONS_TOPIC_ARN"),
        bucket=_need(env, "DATA_BUCKET"),
        idempotency_table=_need(env, "IDEMPOTENCY_TABLE"),
        ticket_table=_need(env, "TICKET_TABLE"),
        accepted_versions=tuple(v.strip() for v in env.get("ACCEPTED_SCHEMA_VERSIONS", "1.0,1.1").split(",") if v.strip()),
        max_receive=int(env.get("MAX_RECEIVE_COUNT", "5")),
        schema_path=Path(env.get("SCHEMA_PATH", HERE / "schemas" / "cancellation-event.v1.json")),
        ref_dir=Path(env.get("REF_DIR", HERE / "ref")),
    )
