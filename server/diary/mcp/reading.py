"""What the three MCP tools return (SPEC section 2.3). Plain functions over a read-only
connection, so they can be tested without a server.

Every answer is text, at most MAX_CHARS characters, and covers only done notes that
have text. Days are local_date, and each time is shown in the note's own time zone.
"""

from __future__ import annotations

import base64
import binascii
import sqlite3
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

from diary.core.notes import EFFECTIVE_TEXT, plain_words_query
from diary.core.timeutil import parse_instant

MAX_CHARS = 30_000
LIST_TEXT_CHARS = 1_500  # list_notes shortens longer notes; get_note has the full text
PAGE_ROWS = 200
MAX_SEARCH_LIMIT = 50
# Room kept at the end of a page for the line that says how to get the next one.
FOOTER_ROOM = 300

DONE_WITH_TEXT = f"status = 'done' AND TRIM(COALESCE({EFFECTIVE_TEXT}, '')) <> ''"


class ReadError(ValueError):
    """A problem with the request that Claude can fix, such as a bad date."""


@dataclass(frozen=True)
class DateRange:
    start: str
    end: str


def date_range(start_date: str | None, end_date: str | None) -> DateRange | None:
    """Checks YYYY-MM-DD dates. end_date defaults to start_date. None means all dates."""
    if not start_date and not end_date:
        return None
    start = _check_date(start_date or end_date, "start_date")
    end = _check_date(end_date or start_date, "end_date")
    if end < start:
        raise ReadError("end_date is before start_date.")
    return DateRange(start, end)


def _check_date(value: str, name: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise ReadError(f"{name} must be a date like 2026-11-22.") from None


def _when(row: sqlite3.Row) -> str:
    moment = parse_instant(row["recorded_at"]).astimezone(ZoneInfo(row["timezone"]))
    return f"{moment:%H:%M} {row['timezone']}"


def _day_heading(local_date: str) -> str:
    return f"## {local_date} ({date.fromisoformat(local_date):%A})"


def _encode(*parts: object) -> str:
    return base64.urlsafe_b64encode("~".join(map(str, parts)).encode()).decode()


BAD_CURSOR = "The cursor is not valid. Start again without a cursor."


def _decode(cursor: str, count: int) -> list[str]:
    """The parts of a cursor. The last part is always a number."""
    try:
        parts = base64.urlsafe_b64decode(cursor.encode()).decode().split("~")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        parts = []
    if len(parts) != count or not parts[-1].isdigit():
        raise ReadError(BAD_CURSOR)
    return parts


def _shorten(text: str, note_id: str) -> str:
    text = " ".join(text.split())
    if len(text) <= LIST_TEXT_CHARS:
        return text
    rest = len(text) - LIST_TEXT_CHARS
    return (f"{text[:LIST_TEXT_CHARS]}… [{rest:,} more characters: "
            f"call get_note with id {note_id}]")


def list_notes(conn: sqlite3.Connection, start_date: str, end_date: str | None = None,
               cursor: str | None = None) -> str:
    days = date_range(start_date, end_date)
    if days is None:
        raise ReadError("start_date is required, for example 2026-11-22.")
    after: tuple[str, str, int] | None = None
    if cursor:
        after_date, after_time, after_seq = _decode(cursor, 3)
        after = (after_date, after_time, int(after_seq))

    span = days.start if days.start == days.end else f"{days.start} to {days.end}"
    header = (f"Diary notes for {span}, oldest first. Each time is local to where the "
              f"note was recorded.\n")
    out, size, current_day, count, full = [header], len(header), None, 0, False
    while not full:
        where = [DONE_WITH_TEXT, "local_date BETWEEN ? AND ?"]
        params: list[object] = [days.start, days.end]
        if after:
            where.append("(local_date, recorded_at, seq) > (?, ?, ?)")
            params += after
        rows = conn.execute(
            f"""SELECT seq, id, recorded_at, timezone, local_date, {EFFECTIVE_TEXT} AS text
                  FROM notes WHERE {' AND '.join(where)}
                 ORDER BY local_date, recorded_at, seq LIMIT ?""",
            (*params, PAGE_ROWS),
        ).fetchall()
        for row in rows:
            heading = ""
            if row["local_date"] != current_day:
                heading = f"\n{_day_heading(row['local_date'])}\n"
            line = f"- {_when(row)} [id {row['id']}]: {_shorten(row['text'], row['id'])}\n"
            if size + len(heading) + len(line) > MAX_CHARS - FOOTER_ROOM:
                full = True
                break
            out += [heading, line]
            size += len(heading) + len(line)
            current_day, count = row["local_date"], count + 1
            after = (row["local_date"], row["recorded_at"], row["seq"])
        if len(rows) < PAGE_ROWS:
            break

    if count == 0:
        return (f"No finished notes for {span}. Notes that are still being transcribed "
                f"are not shown.")
    if full:
        out.append(f"\n[More notes in this range. Call list_notes again with the same dates "
                   f'and cursor "{_encode(*after)}".]\n')
    return "".join(out)


def search_notes(conn: sqlite3.Connection, query: str, start_date: str | None = None,
                 end_date: str | None = None, limit: int = 20) -> str:
    match = plain_words_query(query or "")
    if match is None:
        raise ReadError("The query needs at least one word.")
    limit = max(1, min(int(limit), MAX_SEARCH_LIMIT))
    days = date_range(start_date, end_date)
    where, params = ["notes_fts MATCH ?", f"n.{DONE_WITH_TEXT}"], [match]
    if days:
        where.append("n.local_date BETWEEN ? AND ?")
        params += [days.start, days.end]
    rows = conn.execute(
        f"""SELECT n.id, n.recorded_at, n.timezone, n.local_date,
                   snippet(notes_fts, 0, '[', ']', '…', 24) AS snippet
              FROM notes_fts JOIN notes n ON n.seq = notes_fts.rowid
             WHERE {' AND '.join(where)} ORDER BY notes_fts.rank LIMIT ?""",
        (*params, limit),
    ).fetchall()
    if not rows:
        return f'No finished notes match "{" ".join(match.replace(chr(34), "").split())}".'
    out = [f"{len(rows)} best matches, best first. Matching words are in [brackets]. "
           f"Call get_note for the full text.\n\n"]
    size = len(out[0])
    for row in rows:
        line = (f"- {row['local_date']} {_when(row)} [id {row['id']}]: "
                f"{' '.join(row['snippet'].split())}\n")
        if size + len(line) > MAX_CHARS - FOOTER_ROOM:
            out.append("\n[More matches were left out. Narrow the dates or lower the limit.]\n")
            break
        out.append(line)
        size += len(line)
    return "".join(out)


def get_note(conn: sqlite3.Connection, id: str, cursor: str | None = None) -> str:
    row = conn.execute(
        f"""SELECT id, recorded_at, timezone, local_date, duration_ms, model,
                   transcript_edited IS NOT NULL AS edited, {EFFECTIVE_TEXT} AS text
              FROM notes WHERE id = ? AND {DONE_WITH_TEXT}""",
        (id,),
    ).fetchone()
    if row is None:
        raise ReadError("No finished note has this id.")
    start = int(_decode(cursor, 1)[0]) if cursor else 0
    text = row["text"]
    if not 0 <= start < len(text):
        raise ReadError("The cursor is not valid for this note. Start again without one.")

    seconds = round(row["duration_ms"] / 1000)
    source = "corrected by hand" if row["edited"] else f"transcribed by {row['model']}"
    header = (f"Note {row['id']}, recorded {row['local_date']} at {_when(row)}, "
              f"{seconds // 60} min {seconds % 60} s long, {source}.\n")
    room = MAX_CHARS - len(header) - FOOTER_ROOM - 100
    end = min(len(text), start + room)
    if start or end < len(text):
        header += f"Characters {start + 1:,} to {end:,} of {len(text):,}.\n"
    body = f"{header}\n{text[start:end]}\n"
    if end < len(text):
        body += (f'\n[The note continues. Call get_note with the same id and cursor '
                 f'"{_encode(end)}".]\n')
    return body
