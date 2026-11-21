from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from diary.core import lifecycle
from diary.core.db import connect
from diary.core.migrate import migrate
from diary.core.settings import Settings

FIXTURES = Path(__file__).parent / "fixtures"
TOKEN = "test-token-0123456789abcdef0123456789abcdef"


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", app_token=TOKEN)


@pytest.fixture
def conn(settings: Settings):
    connection = connect(settings.db_path)
    migrate(connection)
    yield connection
    connection.close()


@pytest.fixture
def add_note(conn):
    """Insert a pending note directly, with a rising created_at so order is known."""
    counter = iter(range(1, 10_000))

    def _add(*, recorded_at="2026-11-22T01:35:00.000Z", timezone="Asia/Kolkata",
             local_date="2026-11-22") -> str:
        n = next(counter)
        note_id = str(uuid.uuid4())
        lifecycle.insert_pending(
            conn, id=note_id, recorded_at=recorded_at, timezone=timezone,
            local_date=local_date, duration_ms=3000, audio_path=f"audio/2026/11/{note_id}.m4a",
            audio_bytes=100, audio_sha256="0" * 64, now=f"2026-11-22T02:00:{n:02d}.000Z",
        )
        return note_id

    return _add


@pytest.fixture
def clip() -> bytes:
    return (FIXTURES / "bench.m4a").read_bytes()


@pytest.fixture
def other_clip() -> bytes:
    return (FIXTURES / "gym.m4a").read_bytes()
