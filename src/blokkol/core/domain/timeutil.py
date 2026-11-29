"""Timestamp helpers. Storage format: ISO-8601 UTC, e.g. ``2026-10-10T11:35:00Z``.

The original local offset travels separately as ``tz_offset_min`` so the wall-clock
time the user saw can always be reconstructed.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from blokkol.core.domain.errors import ValidationError

_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now() -> datetime:
    return datetime.now(UTC)


def to_utc_string(moment: datetime) -> str:
    """Format as UTC text. Naive datetimes are interpreted as already being UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC).strftime(_FORMAT)


def offset_minutes(moment: datetime) -> int:
    """UTC offset of ``moment`` in minutes (0 for naive datetimes)."""
    offset = moment.utcoffset()
    return 0 if offset is None else int(offset.total_seconds() // 60)


def parse_utc_string(text: str) -> datetime:
    try:
        return datetime.strptime(text, _FORMAT).replace(tzinfo=UTC)
    except ValueError:
        raise ValidationError(f"not a UTC timestamp: {text!r}") from None


def local_date(occurred_at: str, tz_offset_min: int) -> date:
    """The calendar date the user experienced (UTC time shifted by the stored offset)."""
    return (parse_utc_string(occurred_at) + timedelta(minutes=tz_offset_min)).date()


def local_datetime(occurred_at: str, tz_offset_min: int) -> datetime:
    """The naive wall-clock datetime the user experienced."""
    return (parse_utc_string(occurred_at) + timedelta(minutes=tz_offset_min)).replace(tzinfo=None)


def date_at_midnight_utc(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)
