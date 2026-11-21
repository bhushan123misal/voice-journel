"""Time helpers. Stored times are UTC, ISO 8601, millisecond precision, ending in Z."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def to_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def utc_now_iso() -> str:
    return to_iso(datetime.now(UTC))


def parse_instant(text: str) -> datetime:
    """Parse an ISO 8601 time that carries an offset (or Z). Returns it in UTC."""
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("time has no offset")
    return moment.astimezone(UTC)


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False
    return True


def local_date(moment: datetime, timezone: str) -> str:
    """The calendar date at the place of recording, as YYYY-MM-DD."""
    return moment.astimezone(ZoneInfo(timezone)).date().isoformat()
