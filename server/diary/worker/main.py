"""The transcription worker (SPEC sections 2.3 and 5). One job at a time."""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path

from diary.core import lifecycle
from diary.core.db import connect
from diary.core.migrate import schema_version
from diary.core.settings import Settings, load_settings
from diary.core.timeutil import utc_now_iso
from diary.worker.transcriber import Transcriber

log = logging.getLogger("diary.worker")

IDLE_SECONDS = 2.0
HEARTBEAT_SECONDS = 10.0


class StopRequested(Exception):
    """Raised inside a job when the worker is told to stop."""


def write_heartbeat(path: Path) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(utc_now_iso())
    os.replace(temp, path)


class Worker:
    def __init__(
        self,
        settings: Settings,
        transcriber: Transcriber,
        conn: sqlite3.Connection,
        now: Callable[[], str] = utc_now_iso,
    ) -> None:
        self.settings = settings
        self.transcriber = transcriber
        self.conn = conn
        self.now = now
        self.stop = threading.Event()
        self.current_id: str | None = None

    def start(self) -> int:
        """Notes still transcribing were abandoned by a crash. Put them back."""
        count = lifecycle.reset_at_start(self.conn, self.now())
        if count:
            log.warning("reset %d note(s) left in transcribing", count)
        return count

    def run_once(self) -> bool:
        """Claim one note and transcribe it. Returns False if there was nothing to do."""
        note = lifecycle.claim(self.conn, self.now())
        if note is None:
            return False
        note_id = note["id"]
        self.current_id = note_id
        try:
            text = self.transcriber.transcribe(self.settings.data_dir / note["audio_path"])
        except StopRequested:
            lifecycle.release(self.conn, note_id, self.now())
            log.info("released %s on stop", note_id)
            raise
        except Exception as error:
            status = lifecycle.fail(self.conn, note_id, f"{type(error).__name__}: {error}",
                                    self.now())
            log.exception("transcription of %s failed; now %s", note_id, status)
            return True
        finally:
            self.current_id = None
        saved = lifecycle.finish(self.conn, note_id, text, self.transcriber.name, self.now())
        log.info("%s %s (attempt %d)", note_id, "done" if saved else "was deleted meanwhile",
                 note["attempts"])
        return True

    def run_forever(self) -> None:
        self.start()
        while not self.stop.is_set():
            try:
                if not self.run_once():
                    self.stop.wait(IDLE_SECONDS)
            except StopRequested:
                break

    def request_stop(self, *_args) -> None:
        """Signal handler. Interrupts the current job so its note can be released."""
        self.stop.set()
        if self.current_id is not None:
            raise StopRequested


def wait_for_schema(settings: Settings, stop: threading.Event) -> sqlite3.Connection | None:
    """The API applies migrations. Wait until it has done so."""
    while not stop.is_set():
        if settings.db_path.exists():
            conn = connect(settings.db_path)
            if schema_version(conn) > 0:
                return conn
            conn.close()
        log.info("waiting for the API to create the database")
        stop.wait(IDLE_SECONDS)
    return None


def heartbeat_loop(path: Path, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            write_heartbeat(path)
        except OSError:
            log.exception("could not write the heartbeat")
        stop.wait(HEARTBEAT_SECONDS)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    settings = load_settings()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())

    conn = wait_for_schema(settings, stop)
    if conn is None:
        return

    from diary.worker.transcriber import WhisperTranscriber

    started = time.monotonic()
    transcriber = WhisperTranscriber(settings)
    log.info("model %s loaded in %.1f s", transcriber.name, time.monotonic() - started)

    worker = Worker(settings, transcriber, conn)
    worker.stop = stop
    signal.signal(signal.SIGTERM, worker.request_stop)
    signal.signal(signal.SIGINT, worker.request_stop)
    threading.Thread(target=heartbeat_loop, args=(settings.heartbeat_path, stop),
                     daemon=True).start()
    try:
        worker.run_forever()
    finally:
        conn.close()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
