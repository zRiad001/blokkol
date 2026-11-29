"""Parsing of user-typed dates and times, shared by every app (CLI and GUI)."""

from __future__ import annotations

from datetime import date, datetime

from blokkol.core.domain.errors import ValidationError
from blokkol.core.domain.models import Period


def parse_when(text: str | None) -> datetime:
    """Parse ``--at``. Naive values are local time; the local UTC offset is recorded."""
    if not text:
        return datetime.now().astimezone()
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).astimezone()
        except ValueError:
            continue
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"cannot read date/time {text!r}; use YYYY-MM-DD [HH:MM]") from None
    return moment if moment.tzinfo else moment.astimezone()


def parse_day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValidationError(f"cannot read date {text!r}; use YYYY-MM-DD") from None


def parse_month(text: str) -> Period:
    try:
        year, month = (int(part) for part in text.split("-"))
        return Period.month(year, month)
    except ValueError:
        raise ValidationError(f"cannot read month {text!r}; use YYYY-MM") from None
