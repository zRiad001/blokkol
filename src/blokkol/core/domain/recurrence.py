"""RRULE expansion (RFC 5545) using python-dateutil, which is pure Python."""

from __future__ import annotations

from datetime import date, datetime, time

from dateutil.rrule import rrulebase, rrulestr

from blokkol.core.domain.errors import ValidationError


def validate_rrule(rrule: str, starts_on: date) -> None:
    """Raise ``ValidationError`` unless ``rrule`` parses and yields at least one date."""
    parsed = _parse(rrule, starts_on)
    if parsed.after(datetime.combine(starts_on, time.min), inc=True) is None:
        raise ValidationError(f"rrule never produces an occurrence: {rrule!r}")


def occurrences(
    rrule: str, starts_on: date, until: date, ends_on: date | None = None
) -> list[date]:
    """All occurrence dates in ``[starts_on, min(until, ends_on)]``, in order."""
    last = until if ends_on is None else min(until, ends_on)
    if last < starts_on:
        return []
    parsed = _parse(rrule, starts_on)
    start = datetime.combine(starts_on, time.min)
    stop = datetime.combine(last, time.max)
    return [d.date() for d in parsed.between(start, stop, inc=True)]


def _parse(rrule: str, starts_on: date) -> rrulebase:
    text = rrule.strip()
    if text.upper().startswith("RRULE:"):
        text = text[6:]
    if not text:
        raise ValidationError("rrule is empty")
    try:
        return rrulestr(text, dtstart=datetime.combine(starts_on, time.min))
    except (ValueError, TypeError, KeyError) as exc:
        raise ValidationError(f"invalid rrule {rrule!r}: {exc}") from exc
