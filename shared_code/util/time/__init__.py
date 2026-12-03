"""Time helpers."""

import datetime as dt
from zoneinfo import ZoneInfo

# the timezone users see; the database and application clock stay in UTC
DISPLAY_TIMEZONE = ZoneInfo("Europe/Amsterdam")


def utcnow() -> dt.datetime:
    """Replacement for deprecated `datetime.utcnow()`."""
    return dt.datetime.now(dt.UTC)


def ensure_utc(timestamp: dt.datetime) -> dt.datetime:
    """Return a timezone-aware UTC datetime for naive or aware inputs."""
    if timestamp.tzinfo is None:
        return timestamp.replace(tzinfo=dt.UTC)
    return timestamp.astimezone(dt.UTC)


def to_display_timezone(timestamp: dt.datetime) -> dt.datetime:
    """Convert a UTC datetime (naive values are assumed to be UTC) to the timezone users see."""
    return ensure_utc(timestamp).astimezone(DISPLAY_TIMEZONE)


def display_today() -> dt.date:
    """Return today's date as users see it, rather than the UTC date."""
    return to_display_timezone(utcnow()).date()


def timezone_aware_timedelta(first: dt.datetime, second: dt.datetime) -> dt.timedelta:
    """Return a timedelta after aligning aware/naive datetimes defensively."""
    if not (first.tzinfo and second.tzinfo):
        first = first.replace(tzinfo=None)
        second = second.replace(tzinfo=None)

    return first - second


def normalize_timestamp(timestamp: str | dt.datetime | int) -> str:
    """Normalize supported timestamp inputs to an ISO string value."""
    if isinstance(timestamp, int | float):
        timestamp = dt.datetime.fromtimestamp(timestamp, dt.UTC)
    if isinstance(timestamp, dt.datetime):
        return timestamp.isoformat()
    return str(timestamp)
