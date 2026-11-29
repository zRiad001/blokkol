from __future__ import annotations

from datetime import date

import pytest

from blokkol.core.domain.errors import ValidationError
from blokkol.core.domain.recurrence import occurrences, validate_rrule


def test_monthly_on_the_first() -> None:
    days = occurrences("FREQ=MONTHLY;BYMONTHDAY=1", date(2026, 1, 1), date(2026, 4, 30))
    assert days == [date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1), date(2026, 4, 1)]


def test_until_is_inclusive_and_ends_on_clamps() -> None:
    rule = "FREQ=MONTHLY;BYMONTHDAY=1"
    assert occurrences(rule, date(2026, 1, 1), date(2026, 3, 1))[-1] == date(2026, 3, 1)
    assert (
        len(occurrences(rule, date(2026, 1, 1), date(2026, 12, 31), ends_on=date(2026, 2, 15))) == 2
    )


def test_weekly_and_rrule_prefix() -> None:
    days = occurrences("RRULE:FREQ=WEEKLY", date(2026, 1, 5), date(2026, 1, 26))
    assert days == [date(2026, 1, 5), date(2026, 1, 12), date(2026, 1, 19), date(2026, 1, 26)]


def test_nothing_before_start() -> None:
    assert occurrences("FREQ=DAILY", date(2026, 5, 1), date(2026, 4, 1)) == []


@pytest.mark.parametrize("bad", ["", "   ", "NOT A RULE", "FREQ=SOMETIMES"])
def test_invalid_rules_raise_validation_error(bad: str) -> None:
    with pytest.raises(ValidationError):
        validate_rrule(bad, date(2026, 1, 1))


def test_rule_that_never_fires_is_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_rrule("FREQ=DAILY;UNTIL=20200101T000000", date(2026, 1, 1))
