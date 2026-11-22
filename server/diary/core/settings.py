"""Settings read from environment variables."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    app_token: str = ""
    whisper_model: str = "small.en"
    model_dir: Path | None = None
    cpu_threads: int = 2
    rate_limit_per_minute: int = 120

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "notes.db"

    @property
    def audio_dir(self) -> Path:
        return self.data_dir / "audio"

    @property
    def incoming_dir(self) -> Path:
        return self.audio_dir / ".incoming"

    @property
    def heartbeat_path(self) -> Path:
        return self.data_dir / "worker.heartbeat"

    @property
    def backup_status_path(self) -> Path:
        """Written by deploy/backup.sh: "ok <time>" or "failed <time> <step>"."""
        return self.data_dir / "backup.status"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    model_dir = env.get("WHISPER_MODEL_DIR")
    per_minute = int(env.get("RATE_LIMIT_PER_MINUTE", "120"))
    if per_minute < 1:
        raise RuntimeError("RATE_LIMIT_PER_MINUTE must be at least 1")
    return Settings(
        data_dir=Path(env.get("DIARY_DATA_DIR", "/data")),
        app_token=env.get("APP_TOKEN", ""),
        whisper_model=env.get("WHISPER_MODEL", "small.en"),
        model_dir=Path(model_dir) if model_dir else None,
        cpu_threads=int(env.get("WHISPER_THREADS", "2")),
        rate_limit_per_minute=per_minute,
    )
