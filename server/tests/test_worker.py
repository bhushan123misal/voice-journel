from __future__ import annotations

import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from diary.core import lifecycle, notes
from diary.worker import transcriber as transcriber_module
from diary.worker.main import StopRequested, Worker, write_heartbeat

from .conftest import FIXTURES

NOW = "2026-11-22T03:00:00.000Z"


class FakeTranscriber:
    name = "fake"

    def __init__(self, result="Called mom.", before=None):
        self.result = result
        self.before = before
        self.seen: list[Path] = []

    def transcribe(self, audio: Path, should_stop=lambda: False) -> str:
        self.seen.append(audio)
        if self.before:
            self.before()
        if should_stop():
            raise StopRequested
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
    assert row["attempts"] == 3
    assert row["last_error"].startswith("Transcription failed (RuntimeError)")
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

    text = WhisperTranscriber(load_settings()).transcribe(
        FIXTURES / "bench.m4a", lambda: False).lower()
    assert "bench" in text
    assert "reps" in text
    assert "45" in text or "forty" in text


# --- Edge cases found by the PR #1 reviews ---------------------------------------------------



def test_stop_signal_handler_never_raises(settings, conn):
    worker = make_worker(settings, conn, FakeTranscriber())
    worker.request_stop()
    assert worker.stop.is_set()


def test_stop_during_a_job_counts_like_an_error(settings, conn, add_note):
    note_id = add_note()
    worker = make_worker(settings, conn, FakeTranscriber())
    worker.transcriber.before = worker.request_stop
    with pytest.raises(StopRequested):
        worker.run_once()
    row = notes.get(conn, note_id)
    assert (row["status"], row["attempts"], row["last_error"]) == (
        "pending", 1, lifecycle.ABANDONED)


def test_a_locked_database_does_not_lose_the_transcript(settings, conn, add_note, monkeypatch):
    note_id = add_note()
    real_finish, calls = lifecycle.finish, []

    def flaky_finish(*args, **kwargs):
        calls.append(1)
        if len(calls) <= 2:
            raise sqlite3.OperationalError("database is locked")
        return real_finish(*args, **kwargs)

    monkeypatch.setattr(lifecycle, "finish", flaky_finish)
    worker = make_worker(settings, conn, FakeTranscriber())
    worker.db_retry_delay = 0
    assert worker.run_once() is True
    assert notes.get(conn, note_id)["status"] == "done"


def test_stored_errors_do_not_show_server_paths(settings, conn, add_note):
    note_id = add_note()
    missing = FileNotFoundError(2, "No such file or directory", "/data/audio/2026/11/x.m4a")
    make_worker(settings, conn, FakeTranscriber(result=missing)).run_once()
    assert "/data" not in notes.get(conn, note_id)["last_error"]


def test_worker_refuses_to_run_without_a_local_model(settings, tmp_path):
    with pytest.raises(RuntimeError):
        transcriber_module.model_source(settings)  # WHISPER_MODEL_DIR unset
    with pytest.raises(RuntimeError):
        transcriber_module.model_source(replace(settings, model_dir=tmp_path / "missing"))
    (tmp_path / "models" / "small.en").mkdir(parents=True)
    found = transcriber_module.model_source(replace(settings, model_dir=tmp_path / "models"))
    assert found == str(tmp_path / "models" / "small.en")


class Segment:
    def __init__(self, text):
        self.text = text


def segments_that_stop(texts, stop_after):
    """Fake faster-whisper segments. The stop flag is set while segment `stop_after` decodes."""
    flag = {"stop": False}

    def generate():
        for index, text in enumerate(texts):
            if index == stop_after:
                flag["stop"] = True
            yield Segment(text)

    return generate(), lambda: flag["stop"]


def test_stop_during_the_last_segment_keeps_the_transcript():
    segments, should_stop = segments_that_stop(["Called", "mom."], stop_after=1)
    assert transcriber_module.collect_text(segments, should_stop) == "Called mom."


def test_stop_with_segments_left_stops():
    segments, should_stop = segments_that_stop(["one", "two", "three"], stop_after=0)
    with pytest.raises(StopRequested):
        transcriber_module.collect_text(segments, should_stop)


def test_silent_clip_is_done_with_empty_text(settings, conn, add_note):
    """Planned behaviour: no speech gives a done note with empty text (the app shows it)."""
    note_id = add_note()
    make_worker(settings, conn, FakeTranscriber(result="")).run_once()
    row = notes.get(conn, note_id)
    assert (row["status"], notes.effective_text(row)) == ("done", "")
