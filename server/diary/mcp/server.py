"""The MCP server: three read-only tools over notes.db (SPEC section 2.3).

It opens the database read-only, sees only /data/db, and never sees audio
(CLAUDE.md rule 2). Run it with `uvicorn diary.mcp.main:app --port 8001`.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.auth import AuthProvider
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.middleware import Middleware

from diary.core.db import connect_readonly
from diary.core.ratelimit import RateLimit
from diary.mcp import reading
from diary.mcp.auth import (
    REGISTRATIONS_PER_HOUR,
    REGISTRATIONS_PER_HOUR_IN_ALL,
    McpSettings,
    build_auth,
)

INSTRUCTIONS = """\
This is my voice diary. During the day I record short spoken notes on my phone, such as
"I'm at the gym", "bench 45 kg for 3 reps", "called mom" or "need to buy groceries
tomorrow". Each note is transcribed, so these tools return what I said, as text.

Every note belongs to the calendar day where I recorded it (its local date), and its
time is shown in the time zone where I was. For a question about a day, such as
"What did I do today?", list that whole day with list_notes and answer from all of it:
what I did, in order, and anything I said I still have to do. Use search_notes to find
a topic across many days. Transcripts can mishear names and numbers.
"""

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False,
                            idempotent_hint=True, open_world_hint=False)
DATE = "A date as YYYY-MM-DD, the local date where the notes were recorded."

ConnectionFactory = Callable[[], sqlite3.Connection]


def build_server(db_path: Path, auth: AuthProvider | None = None) -> FastMCP:
    def open_db() -> sqlite3.Connection:
        return connect_readonly(db_path)

    return build_server_with(open_db, auth)


def build_server_with(open_db: ConnectionFactory, auth: AuthProvider | None = None) -> FastMCP:
    server = FastMCP("Voice diary", instructions=INSTRUCTIONS, auth=auth,
                     mask_error_details=True)

    @contextmanager
    def reader() -> Iterator[sqlite3.Connection]:
        try:
            conn = open_db()
        except sqlite3.Error:
            raise ToolError("The diary database cannot be read right now. Try again in a "
                            "minute.") from None
        try:
            yield conn
        except reading.ReadError as error:
            raise ToolError(str(error)) from None
        except sqlite3.Error:
            raise ToolError("The diary database cannot be read right now. Try again in a "
                            "minute.") from None
        finally:
            conn.close()

    @server.tool(annotations=READ_ONLY)
    def list_notes(
        start_date: Annotated[str, Field(description=DATE + " The first day to list.")],
        end_date: Annotated[str | None, Field(
            description=DATE + " The last day to list. Leave it out for one day.")] = None,
        cursor: Annotated[str | None, Field(
            description="Only to continue a long list: the cursor from the previous answer."
        )] = None,
    ) -> str:
        """List my diary notes for a day or a range of days, oldest first, with the time of
        each. Use it for questions like "What did I do today?" or "What happened last week?".
        Very long notes are shortened here; get_note has the full text."""
        with reader() as conn:
            return reading.list_notes(conn, start_date, end_date, cursor)

    @server.tool(annotations=READ_ONLY)
    def search_notes(
        query: Annotated[str, Field(description=(
            "Plain words to look for, such as \"tattoo\" or \"bench press\". Every word must "
            "appear. Word forms match too: \"bench\" finds \"benched\"."))],
        start_date: Annotated[str | None, Field(description=DATE + " Optional.")] = None,
        end_date: Annotated[str | None, Field(description=DATE + " Optional.")] = None,
        limit: Annotated[int, Field(ge=1, le=reading.MAX_SEARCH_LIMIT,
                                    description="How many matches to return.")] = 20,
    ) -> str:
        """Search all my diary notes for words, best matches first, with a short extract
        of each. Use it to find a topic across many days, such as everything I said about
        a tattoo."""
        with reader() as conn:
            return reading.search_notes(conn, query, start_date, end_date, limit)

    @server.tool(annotations=READ_ONLY)
    def get_note(
        id: Annotated[str, Field(description="The note's id, as shown by the other tools.")],
        cursor: Annotated[str | None, Field(
            description="Only to continue a long note: the cursor from the previous answer."
        )] = None,
    ) -> str:
        """Get the full text of one diary note. A very long note comes in parts."""
        with reader() as conn:
            return reading.get_note(conn, id, cursor)

    return server


def build_app(settings: McpSettings):
    """The MCP server as the container runs it: the tools behind the one-account sign-in.

    Only requests for mcp.<domain> are served, which blocks DNS rebinding. Each client is
    limited to RATE_LIMIT_PER_MINUTE requests (step 5.4), and to a few client
    registrations an hour, with a cap for everyone together, because each one is a
    record that is kept.
    """
    server = build_server(settings.db_path, auth=build_auth(settings))
    return server.http_app(
        path="/mcp", host_origin_protection=True,
        allowed_hosts=[settings.host], allowed_origins=[settings.base_url],
        middleware=[
            Middleware(RateLimit, per_minute=settings.rate_limit_per_minute),
            Middleware(RateLimit, per_hour=REGISTRATIONS_PER_HOUR, only=frozenset({"/register"})),
            Middleware(RateLimit, per_hour=REGISTRATIONS_PER_HOUR_IN_ALL,
                       only=frozenset({"/register"}), shared=True),
        ])
