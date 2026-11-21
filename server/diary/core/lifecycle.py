"""The note lifecycle (SPEC section 5).

Every change of a note's status happens in one of these functions, and each one is a
single transaction. Nothing else in the code writes the status column.
"""

from __future__ import annotations

import sqlite3
from enum import Enum

from diary.core.db import transaction

MAX_ATTEMPTS = 3
ABANDONED = "worker stopped during transcription"


class Outcome(Enum):
    OK = "ok"
    NOT_FOUND = "not_found"
    WRONG_STATE = "wrong_state"


def insert_pending(
    conn: sqlite3.Connection,
    *,
    id: str,
    recorded_at: str,
    timezone: str,
    local_date: str,
    duration_ms: int,
    audio_path: str,
    audio_bytes: int,
    audio_sha256: str,
    now: str,
) -> None:
    """Store a new note as pending. The caller owns the transaction."""
    conn.execute(
        """INSERT INTO notes (id, recorded_at, timezone, local_date, duration_ms, audio_path,
                              audio_bytes, audio_sha256, status, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
        (id, recorded_at, timezone, local_date, duration_ms, audio_path, audio_bytes,
         audio_sha256, now, now),
    )


def claim(conn: sqlite3.Connection, now: str) -> sqlite3.Row | None:
    """pending -> transcribing for the oldest pending note. Counts one attempt.

    It is one SQL statement, so two claims can never return the same note.
    """
    return conn.execute(
        """UPDATE notes
              SET status = 'transcribing', attempts = attempts + 1,
                  claimed_at = ?, updated_at = ?
            WHERE seq = (SELECT seq FROM notes WHERE status = 'pending'
                          ORDER BY created_at, seq LIMIT 1)
        RETURNING *""",
        (now, now),
    ).fetchone()


def finish(conn: sqlite3.Connection, id: str, text: str, model: str, now: str) -> bool:
    """transcribing -> done. Saves the transcript and writes the search entry.

    Does nothing, and returns False, if the note is gone or no longer transcribing.
    """
    with transaction(conn):
        row = conn.execute(
            """UPDATE notes
                  SET status = 'done', transcript_original = ?, model = ?,
                      last_error = NULL, claimed_at = NULL, updated_at = ?
                WHERE id = ? AND status = 'transcribing'
            RETURNING seq""",
            (text, model, now, id),
        ).fetchone()
        if row is None:
            return False
        conn.execute("INSERT INTO notes_fts (rowid, text) VALUES (?, ?)", (row["seq"], text))
        return True


def _back_to_queue(conn: sqlite3.Connection, where: str, params: tuple, error: str, now: str):
    return conn.execute(
        f"""UPDATE notes
               SET status = CASE WHEN attempts >= {MAX_ATTEMPTS} THEN 'failed' ELSE 'pending' END,
                   last_error = ?, claimed_at = NULL, updated_at = ?
             WHERE status = 'transcribing' AND {where}
         RETURNING status""",
        (error, now, *params),
    ).fetchall()


def fail(conn: sqlite3.Connection, id: str, error: str, now: str) -> str | None:
    """transcribing -> pending, or failed if that was the third attempt.

    Returns the new status, or None if the note is gone or no longer transcribing.
    """
    rows = _back_to_queue(conn, "id = ?", (id,), error, now)
    return rows[0]["status"] if rows else None


def reset_at_start(conn: sqlite3.Connection, now: str) -> int:
    """Treat every transcribing note as failed once: a crash left it behind.

    Called when the worker starts. Returns how many notes were reset.
    """
    return len(_back_to_queue(conn, "1 = 1", (), ABANDONED, now))


def release(conn: sqlite3.Connection, id: str, now: str) -> bool:
    """transcribing -> pending without using up the attempt. Used on a stop signal."""
    row = conn.execute(
        """UPDATE notes
              SET status = 'pending', attempts = MAX(attempts - 1, 0),
                  claimed_at = NULL, updated_at = ?
            WHERE id = ? AND status = 'transcribing'
        RETURNING seq""",
        (now, id),
    ).fetchone()
    return row is not None


def _status_of(conn: sqlite3.Connection, id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT seq, status, audio_path FROM notes WHERE id = ?", (id,)).fetchone()


def retry(conn: sqlite3.Connection, id: str, now: str) -> Outcome:
    """failed -> pending, with attempts back to 0."""
    with transaction(conn):
        row = _status_of(conn, id)
        if row is None:
            return Outcome.NOT_FOUND
        if row["status"] != "failed":
            return Outcome.WRONG_STATE
        conn.execute(
            """UPDATE notes SET status = 'pending', attempts = 0, last_error = NULL,
                                updated_at = ? WHERE seq = ?""",
            (now, row["seq"]),
        )
        return Outcome.OK


def edit(conn: sqlite3.Connection, id: str, text: str, now: str) -> Outcome:
    """Save an edited transcript on a done note and update its search entry."""
    with transaction(conn):
        row = _status_of(conn, id)
        if row is None:
            return Outcome.NOT_FOUND
        if row["status"] != "done":
            return Outcome.WRONG_STATE
        conn.execute(
            "UPDATE notes SET transcript_edited = ?, updated_at = ? WHERE seq = ?",
            (text, now, row["seq"]),
        )
        conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (row["seq"],))
        conn.execute("INSERT INTO notes_fts (rowid, text) VALUES (?, ?)", (row["seq"], text))
        return Outcome.OK


def delete(conn: sqlite3.Connection, id: str) -> str | None:
    """Remove the note and its search entry, in any state.

    Returns the audio path so the caller can remove the file, or None if there was no note.
    """
    with transaction(conn):
        row = _status_of(conn, id)
        if row is None:
            return None
        conn.execute("DELETE FROM notes_fts WHERE rowid = ?", (row["seq"],))
        conn.execute("DELETE FROM notes WHERE seq = ?", (row["seq"],))
        return row["audio_path"]
