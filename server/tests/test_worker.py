from __future__ import annotations

from pathlib import Path

import pytest

from diary.core import lifecycle, notes
from diary.worker.main import StopRequested, Worker, write_heartbeat

from .conftest import FIXTURES

NOW = "2026-11-22T03:00:00.000Z"


class FakeTranscriber:
    name = "fake"

    def __init__(self, result="Called mom.", before=None):
        self.result = result
        self.before = before
        self.seen: list[Path] = []

    def transcribe(self, audio: Path) -> str:
        self.seen.append(audio)
        if self.before:
            self.before()
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def make_worker(settings, conn, transcriber):
    return Worker(settings, transcriber, conn, now=lambda: NOW)


def test_pending_note_becomes_done(settings, conn, add_note):
    note_id = add_note()
    transcriber = FakeTranscriber()
    worker = make_worker(settings, conn, transcriber)

    assert worker.run_once() is True
    row = notes.get(conn, note_id)
    assert (row["status"], row["transcript_original"], row["model"], row["attempts"]) == (
        "done", "Called mom.", "fake", 1)
    assert transcriber.seen == [settings.data_dir / row["audio_path"]]
    assert [r["id"] for r in notes.search(conn, "mom")] == [note_id]
    assert worker.run_once() is False


def test_error_requeues_then_fails_on_the_third_attempt(settings, conn, add_note):
    note_id = add_note()
    worker = make_worker(settings, conn, FakeTranscriber(result=RuntimeError("bad audio")))

    for expected in ("pending", "pending", "failed"):
        assert worker.run_once() is True
        assert notes.get(conn, note_id)["status"] == expected
    row = notes.get(conn, note_id)
    assert (row["attempts"], row["last_error"]) == (3, "RuntimeError: bad audio")
    assert worker.run_once() is False


def test_note_deleted_during_the_job_stays_deleted(settings, conn, add_note):
    note_id = add_note()
    transcriber = FakeTranscriber(before=lambda: lifecycle.delete(conn, note_id))
    assert make_worker(settings, conn, transcriber).run_once() is True
    assert notes.get(conn, note_id) is None
    assert conn.execute("SELECT count(*) FROM notes_fts").fetchone()[0] == 0


def test_start_resets_abandoned_notes(settings, conn, add_note):
    note_id = add_note()
    lifecycle.claim(conn, NOW)
    worker = make_worker(settings, conn, FakeTranscriber())
    assert worker.start() == 1
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"]) == ("pending", 1)


def test_stop_during_a_job_releases_the_note(settings, conn, add_note):
    note_id = add_note()
    worker = make_worker(settings, conn, FakeTranscriber(result=StopRequested()))
    with pytest.raises(StopRequested):
        worker.run_once()
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"]) == ("pending", 0)


def test_oldest_note_goes_first(settings, conn, add_note):
    first, second = add_note(), add_note()
    worker = make_worker(settings, conn, FakeTranscriber())
    worker.run_once()
    assert notes.get(conn, first)["status"] == "done"
    assert notes.get(conn, second)["status"] == "pending"


def test_heartbeat_file_is_written(settings):
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    write_heartbeat(settings.heartbeat_path)
    assert settings.heartbeat_path.read_text().endswith("Z")


@pytest.mark.slow
def test_real_model_hears_the_bench_clip():
    """Needs the model folder: WHISPER_MODEL_DIR, filled by diary.worker.fetch_model."""
    from diary.core.settings import load_settings
    from diary.worker.transcriber import WhisperTranscriber

    text = WhisperTranscriber(load_settings()).transcribe(FIXTURES / "bench.m4a").lower()
    assert "bench" in text
    assert "reps" in text
    assert "45" in text or "forty" in text
