"""All configuration comes from the environment (set in day6/template.yaml). Nothing is hard-coded elsewhere."""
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
    archive_stream: str
    accepted_versions: tuple      # schema_version values this consumer may process, e.g. ("1.0",)
    schema_path: Path


def load_config(env=None):
    env = os.environ if env is None else env
    learner = env.get("LEARNER_ID", "").strip()
    if not learner:
        raise ConfigError("LEARNER_ID is not set")
    stream = env.get("ARCHIVE_STREAM", "").strip()
    if not stream:
        raise ConfigError("ARCHIVE_STREAM is not set")
    versions = tuple(v.strip() for v in env.get("ACCEPTED_SCHEMA_VERSIONS", "1.0").split(",") if v.strip())
    return Config(
        learner_id=learner,
        service=env.get("SERVICE_NAME", f"accelya-m6-{learner}-refund-consumer"),
        archive_stream=stream,
        accepted_versions=versions,
        schema_path=Path(env.get("SCHEMA_PATH", HERE / "schemas" / "cancellation-event.v1.json")),
    )
