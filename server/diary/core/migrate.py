"""Apply numbered SQL migrations. The database remembers the last one applied."""

from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def migrate(conn: sqlite3.Connection) -> int:
    """Apply every migration newer than the database's version. Returns the new version."""
    current = schema_version(conn)
    for path in sorted(MIGRATIONS_DIR.glob("[0-9]*.sql")):
        number = int(path.name.split("_", 1)[0])
        if number <= current:
            continue
        script = f"BEGIN IMMEDIATE;\n{path.read_text()}\nPRAGMA user_version = {number};\nCOMMIT;"
        try:
            conn.executescript(script)
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        current = number
    return current
