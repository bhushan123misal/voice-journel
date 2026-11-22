"""The MCP tools (SPEC section 2.3, implementation plan step 2.5)."""

from __future__ import annotations

import asyncio
import base64
import re
import sqlite3
import uuid

import pytest
from fastmcp import Client
from fastmcp.exceptions import ToolError

from diary.core import lifecycle
from diary.core.db import connect_readonly
from diary.mcp import reading
from diary.mcp.reading import MAX_CHARS, ReadError
from diary.mcp.server import build_server, build_server_with

NOW = "2026-11-22T12:00:00.000Z"


@pytest.fixture
def done_note(conn):
    """A note that went through the real lifecycle: pending, claimed, finished."""

    def _add(text: str, *, recorded_at="2026-11-22T01:35:00.000Z", timezone="Asia/Kolkata",
             local_date="2026-11-22", duration_ms=3000) -> str:
        note_id = str(uuid.uuid4())
        lifecycle.insert_pending(
            conn, id=note_id, recorded_at=recorded_at, timezone=timezone,
            local_date=local_date, duration_ms=duration_ms,
            audio_path=f"audio/2026/11/{note_id}.m4a", audio_bytes=100,
            audio_sha256="0" * 64, now=NOW,
        )
        claimed = lifecycle.claim(conn, NOW)
        assert claimed["id"] == note_id
        assert lifecycle.finish(conn, note_id, text, "small.en", NOW)
        return note_id

    return _add


@pytest.fixture
def ro(settings, conn):
    """A read-only connection, as the MCP server opens it, next to the writer."""
    reader = connect_readonly(settings.db_path)
    yield reader
    reader.close()


def ids_in(text: str) -> list[str]:
    return re.findall(r"\[id ([0-9a-f-]{36})\]", text)


def next_cursor(text: str) -> str | None:
    found = re.search(r'cursor "([^"]+)"', text)
    return found.group(1) if found else None


# list_notes

def test_a_day_lists_only_done_notes_with_text_oldest_first(ro, done_note, add_note):
    gym = done_note("I'm at the gym.", recorded_at="2026-11-22T01:35:00.000Z")
    mom = done_note("Called mom.", recorded_at="2026-11-22T08:10:00.000Z")
    done_note("   ", recorded_at="2026-11-22T09:00:00.000Z")  # no speech
    done_note("Yesterday's note.", recorded_at="2026-11-21T08:00:00.000Z",
              local_date="2026-11-21")
    add_note(recorded_at="2026-11-22T10:00:00.000Z")  # still pending

    text = reading.list_notes(ro, "2026-11-22")

    assert ids_in(text) == [gym, mom]
    assert "## 2026-11-22 (Sunday)" in text
    assert "07:05 Asia/Kolkata" in text  # 01:35 UTC is 07:05 in India
    assert "13:40 Asia/Kolkata" in text


def test_notes_from_two_time_zones_on_one_local_day_both_come_back(ro, done_note):
    # 23:30 in New York on the 21st is already the 22nd in UTC, but its day is the 21st.
    new_york = done_note("Landed in New York.", recorded_at="2026-11-22T04:30:00.000Z",
                         timezone="America/New_York", local_date="2026-11-21")
    india = done_note("Left Mumbai.", recorded_at="2026-11-21T03:00:00.000Z",
                      timezone="Asia/Kolkata", local_date="2026-11-21")

    text = reading.list_notes(ro, "2026-11-21")

    assert ids_in(text) == [india, new_york]
    assert "23:30 America/New_York" in text
    assert "08:30 Asia/Kolkata" in text
    assert "No finished notes" in reading.list_notes(ro, "2026-11-22")


def test_a_range_is_listed_day_by_day(ro, done_note):
    a = done_note("Day one.", recorded_at="2026-11-20T05:00:00.000Z", local_date="2026-11-20")
    b = done_note("Day three.", recorded_at="2026-11-22T05:00:00.000Z", local_date="2026-11-22")
    text = reading.list_notes(ro, "2026-11-20", "2026-11-22")
    assert ids_in(text) == [a, b]
    assert text.index("## 2026-11-20") < text.index("## 2026-11-22")


def test_a_long_list_comes_in_pages_under_the_cap(ro, done_note):
    made = [done_note(f"Note number {n}. " + "word " * 100,
                      recorded_at=f"2026-11-22T{n // 60:02d}:{n % 60:02d}:00.000Z")
            for n in range(400)]
    seen, cursor, pages = [], None, 0
    while True:
        text = reading.list_notes(ro, "2026-11-22", cursor=cursor)
        assert len(text) <= MAX_CHARS
        seen += ids_in(text)
        pages += 1
        cursor = next_cursor(text)
        if cursor is None:
            break
    assert pages > 1
    assert seen == made


def test_a_very_long_note_is_shortened_in_the_list(ro, done_note):
    note = done_note("x" * 10_000)
    text = reading.list_notes(ro, "2026-11-22")
    assert f"8,500 more characters: call get_note with id {note}" in text
    assert len(text) < 2_000


def test_an_edited_note_shows_the_edited_text(ro, conn, done_note):
    note = done_note("Bench 54 kg.")
    lifecycle.edit(conn, note, "Bench 45 kg.", NOW)
    assert "Bench 45 kg." in reading.list_notes(ro, "2026-11-22")
    assert "corrected by hand" in reading.get_note(ro, note)


@pytest.mark.parametrize("start, end", [("22-11-2026", None), ("2026-11-22", "nope"),
                                        ("2026-11-22", "2026-11-21"), ("", None)])
def test_bad_dates_get_a_clear_error(ro, start, end):
    with pytest.raises(ReadError):
        reading.list_notes(ro, start, end)


@pytest.mark.parametrize("cursor", [
    "not-a-cursor",
    base64.urlsafe_b64encode(b"2026-11-22~2026-11-22T01:35:00.000Z~abc").decode(),
    base64.urlsafe_b64encode(b"2026-11-22~-1").decode(),
])
def test_a_bad_cursor_gets_a_clear_error(ro, done_note, cursor):
    note = done_note("Something.")
    with pytest.raises(ReadError, match="cursor is not valid"):
        reading.list_notes(ro, "2026-11-22", cursor=cursor)
    with pytest.raises(ReadError, match="cursor is not valid"):
        reading.get_note(ro, note, cursor)


def test_a_made_up_cursor_reaches_claude_as_the_clear_message(settings, done_note):
    done_note("Something.")
    cursor = base64.urlsafe_b64encode(b"a~b~c").decode()
    with pytest.raises(ToolError, match="cursor is not valid"):
        call(build_server(settings.db_path), "list_notes", start_date="2026-11-22",
             cursor=cursor)


# get_note

def test_a_long_note_comes_back_in_pages(ro, done_note):
    full = "".join(f"Sentence {n} of a very long walk. " for n in range(3_000))
    note = done_note(full, duration_ms=1_800_000)
    parts, cursor = [], None
    while True:
        text = reading.get_note(ro, note, cursor)
        assert len(text) <= MAX_CHARS
        assert "30 min 0 s long" in text
        body = text.split("\n\n", 1)[1]
        cursor = next_cursor(text)
        parts.append(body.split("\n\n[The note continues")[0].rstrip("\n"))
        if cursor is None:
            break
    assert len(parts) > 3
    assert "".join(parts) == full


def test_only_done_notes_can_be_fetched(ro, add_note):
    pending = add_note()
    with pytest.raises(ReadError, match="No finished note"):
        reading.get_note(ro, pending)
    with pytest.raises(ReadError):
        reading.get_note(ro, "no-such-id")


# search_notes

def test_search_finds_word_forms_and_marks_the_match(ro, done_note):
    note = done_note("I benched 45 kilos today.")
    done_note("Called mom.")
    text = reading.search_notes(ro, "bench")
    assert ids_in(text) == [note]
    assert "[benched]" in text


def test_search_treats_punctuation_as_plain_text(ro, done_note):
    note = done_note("Thinking about a tattoo, maybe a small one.")
    # Every word must appear, so these keep only words that are in the note.
    for query in ['tattoo (', '"tattoo', "tattoo*", "(tattoo)", "tattoo -small", "tattoo:"]:
        assert ids_in(reading.search_notes(ro, query)) == [note], query
    with pytest.raises(ReadError):
        reading.search_notes(ro, "?!")


def test_search_can_be_limited_to_dates(ro, done_note):
    done_note("Gym.", recorded_at="2026-11-20T05:00:00.000Z", local_date="2026-11-20")
    late = done_note("Gym again.", recorded_at="2026-11-22T05:00:00.000Z")
    assert ids_in(reading.search_notes(ro, "gym", "2026-11-21", "2026-11-22")) == [late]


def test_a_deleted_note_is_not_found(ro, conn, done_note):
    note = done_note("Secret plan.")
    lifecycle.delete(conn, note)
    assert "No finished notes match" in reading.search_notes(ro, "secret")
    assert "No finished notes" in reading.list_notes(ro, "2026-11-22")


# The server and the read-only connection

def call(server, tool: str, **args) -> str:
    async def go():
        async with Client(server) as client:
            result = await client.call_tool(tool, args)
            return result.content[0].text
    return asyncio.run(go())


def test_the_server_offers_three_read_only_tools(settings, conn):
    async def go():
        async with Client(build_server(settings.db_path)) as client:
            return await client.list_tools()
    tools = asyncio.run(go())
    assert sorted(t.name for t in tools) == ["get_note", "list_notes", "search_notes"]
    for tool in tools:
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.destructive_hint is False


def test_the_tools_answer_through_the_server(settings, done_note):
    note = done_note("I'm at the gym.")
    server = build_server(settings.db_path)
    assert note in call(server, "list_notes", start_date="2026-11-22")
    assert note in call(server, "search_notes", query="gym")
    assert "I'm at the gym." in call(server, "get_note", id=note)


def test_a_bad_request_becomes_a_clear_tool_error(settings, conn):
    with pytest.raises(ToolError, match="start_date must be a date"):
        call(build_server(settings.db_path), "list_notes", start_date="today")


def test_an_unreadable_database_says_try_again(settings, tmp_path):
    server = build_server(tmp_path / "missing" / "notes.db")
    with pytest.raises(ToolError, match="Try again in a minute"):
        call(server, "list_notes", start_date="2026-11-22")

    def broken():
        raise sqlite3.OperationalError("disk I/O error")
    with pytest.raises(ToolError, match="Try again in a minute"):
        call(build_server_with(broken), "search_notes", query="gym")


def test_the_read_only_connection_cannot_write_or_create(settings, ro, tmp_path):
    with pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM notes")
    with pytest.raises(sqlite3.OperationalError):
        connect_readonly(tmp_path / "nothing-here.db")
    assert not (tmp_path / "nothing-here.db").exists()
