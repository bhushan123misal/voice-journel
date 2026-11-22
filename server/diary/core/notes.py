"""Read-only queries on notes."""

from __future__ import annotations

import base64
import re
import sqlite3

EFFECTIVE_TEXT = "COALESCE(transcript_edited, transcript_original)"


def get(conn: sqlite3.Connection, id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM notes WHERE id = ?", (id,)).fetchone()


def audio_in_use(conn: sqlite3.Connection, audio_path: str) -> bool:
    """True if any note still points at this audio file."""
    row = conn.execute("SELECT 1 FROM notes WHERE audio_path = ? LIMIT 1", (audio_path,))
    return row.fetchone() is not None


def effective_text(row: sqlite3.Row) -> str | None:
    """The edited transcript if one exists, otherwise the original."""
    edited = row["transcript_edited"]
    return edited if edited is not None else row["transcript_original"]


def _encode_cursor(row: sqlite3.Row) -> str:
    raw = f"{row['recorded_at']}~{row['seq']}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str) -> tuple[str, int]:
    try:
        recorded_at, seq = base64.urlsafe_b64decode(cursor.encode()).decode().rsplit("~", 1)
        return recorded_at, int(seq)
    except Exception as error:  # any malformed cursor is the caller's mistake
        raise ValueError("bad cursor") from error


def list_notes(
    conn: sqlite3.Connection,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 50,
    cursor: str | None = None,
) -> tuple[list[sqlite3.Row], str | None]:
    """Notes newest first, filtered on local_date (both ends included).

    Returns the page and the cursor for the next page, or None on the last page.
    """
    where, params = ["1 = 1"], []
    if start_date:
        where.append("local_date >= ?")
        params.append(start_date)
    if end_date:
        where.append("local_date <= ?")
        params.append(end_date)
    if cursor:
        recorded_at, seq = _decode_cursor(cursor)
        where.append("(recorded_at < ? OR (recorded_at = ? AND seq < ?))")
        params += [recorded_at, recorded_at, seq]
    rows = conn.execute(
        f"""SELECT * FROM notes WHERE {' AND '.join(where)}
             ORDER BY recorded_at DESC, seq DESC LIMIT ?""",
        (*params, limit + 1),
    ).fetchall()
    if len(rows) > limit:
        return rows[:limit], _encode_cursor(rows[limit - 1])
    return rows, None


def plain_words_query(query: str) -> str | None:
    """Turn free text into an FTS5 query of quoted words, so punctuation is never syntax."""
    words = re.findall(r"\w+", query)
    return " ".join(f'"{word}"' for word in words) if words else None


def search(
    conn: sqlite3.Connection,
    query: str,
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 20,
) -> list[sqlite3.Row]:
    """Done notes whose effective text matches every word of the query, best match first."""
    match = plain_words_query(query)
    if match is None:
        return []
    where, params = ["notes_fts MATCH ?", "n.status = 'done'"], [match]
    if start_date:
        where.append("n.local_date >= ?")
        params.append(start_date)
    if end_date:
        where.append("n.local_date <= ?")
        params.append(end_date)
    return conn.execute(
        f"""SELECT n.* FROM notes_fts JOIN notes n ON n.seq = notes_fts.rowid
             WHERE {' AND '.join(where)} ORDER BY notes_fts.rank LIMIT ?""",
        (*params, limit),
    ).fetchall()
