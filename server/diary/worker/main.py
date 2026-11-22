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
from typing import TypeVar

from diary.core import lifecycle
from diary.core.db import connect
from diary.core.migrate import schema_version
from diary.core.settings import Settings, load_settings
from diary.core.timeutil import utc_now_iso
from diary.worker.transcriber import StopRequested, Transcriber

__all__ = ["StopRequested", "Worker", "main", "write_heartbeat"]

log = logging.getLogger("diary.worker")

IDLE_SECONDS = 2.0
HEARTBEAT_SECONDS = 10.0
T = TypeVar("T")


def write_heartbeat(path: Path) -> None:
    temp = path.with_suffix(".tmp")
    temp.write_text(utc_now_iso())
    os.replace(temp, path)


def public_error(error: BaseException) -> str:
    """The error text stored on the note and shown by the API. It never contains paths."""
    return f"Transcription failed ({type(error).__name__}). The worker log has the details."


class Worker:
    def __init__(
        self,
        settings: Settings,
        transcriber: Transcriber,
        conn: sqlite3.Connection,
        now: Callable[[], str] = utc_now_iso,
        stop: threading.Event | None = None,
    ) -> None:
        self.settings = settings
        self.transcriber = transcriber
        self.conn = conn
        self.now = now
        self.stop = stop or threading.Event()
        self.db_attempts = 5
        self.db_retry_delay = 2.0

    def _db(self, operation: Callable[..., T], *args) -> T:
        """Run one lifecycle move, retrying while the database is locked or busy.

        If it still fails, the error ends the worker. Docker restarts it, and the
        reset at start puts any half-done note back in the queue.
        """
        for attempt in range(1, self.db_attempts + 1):
            try:
                return operation(*args)
            except sqlite3.OperationalError:
                if attempt == self.db_attempts:
                    raise
                log.warning("database busy, retrying (%d/%d)", attempt, self.db_attempts)
                time.sleep(self.db_retry_delay)
        raise AssertionError("unreachable")

    def start(self) -> int:
        """Notes still transcribing were abandoned by a crash. Put them back."""
        count = self._db(lifecycle.reset_at_start, self.conn, self.now())
        if count:
            log.warning("reset %d note(s) left in transcribing", count)
        return count

    def run_once(self) -> bool:
        """Claim one note and transcribe it. Returns False if there was nothing to do."""
        note = self._db(lifecycle.claim, self.conn, self.now())
        if note is None:
            return False
        note_id = note["id"]
        try:
            text = self.transcriber.transcribe(
                self.settings.data_dir / note["audio_path"], self.stop.is_set
            )
        except StopRequested:
            # SPEC section 5 treats an abandoned job like an error: the attempt counts.
            status = self._db(lifecycle.fail, self.conn, note_id, lifecycle.ABANDONED, self.now())
            log.info("stopped during %s; it is now %s", note_id, status)
            raise
        except Exception as error:
            log.exception("transcription of %s failed", note_id)
            status = self._db(lifecycle.fail, self.conn, note_id, public_error(error), self.now())
            log.info("%s is now %s", note_id, status)
            return True
        saved = self._db(lifecycle.finish, self.conn, note_id, text, self.transcriber.name,
                         self.now())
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
        """Signal handler. It only sets the stop flag, which the transcriber checks
        between segments; it never interrupts the worker mid-step."""
        self.stop.set()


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

    from diary.worker.transcriber import WhisperTranscriber

    started = time.monotonic()
    transcriber = WhisperTranscriber(settings)  # fails clearly if the model is not on disk
    log.info("model %s loaded in %.1f s", transcriber.name, time.monotonic() - started)

    conn = wait_for_schema(settings, stop)
    if conn is None:
        return
    worker = Worker(settings, transcriber, conn, stop=stop)
    threading.Thread(target=heartbeat_loop, args=(settings.heartbeat_path, stop),
                     daemon=True).start()
    try:
        worker.run_forever()
    finally:
        conn.close()
    log.info("worker stopped")


if __name__ == "__main__":
    main()
