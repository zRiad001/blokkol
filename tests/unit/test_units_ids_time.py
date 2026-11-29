from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from blokkol.core.domain.errors import ValidationError
from blokkol.core.domain.models import Period
from blokkol.core.domain.timeutil import (
    local_date,
    offset_minutes,
    parse_utc_string,
    to_utc_string,
)
from blokkol.core.domain.units import (
    base_quantity,
    format_quantity,
    price_per_base_unit,
    price_per_base_unit_minor,
    quantity_to_milli,
)
from blokkol.core.ids import ID_LENGTH, is_valid_id, new_id

# --- units -------------------------------------------------------------------


def test_grams_priced_per_kilo() -> None:
    # 1500 g for 3.00 EUR is 2.00 EUR/kg (the AGENTS.md acceptance example).
    milli = quantity_to_milli("1500")
    assert price_per_base_unit(300, milli, Decimal("0.001")) == Decimal(200)


def test_kg_and_litres() -> None:
    assert base_quantity(1500, Decimal(1)) == Decimal("1.5")
    assert price_per_base_unit_minor(299, 2000, Decimal(1)) == 150  # 149.5 -> half-up


@pytest.mark.parametrize(
    ("text", "milli"), [("1", 1000), ("1.5", 1500), ("0.001", 1), ("2,0", None)]
)
def test_quantity_to_milli(text: str, milli: int | None) -> None:
    if milli is None:
        with pytest.raises(ValidationError):
            quantity_to_milli(text)
    else:
        assert quantity_to_milli(text) == milli


def test_zero_quantity_rejected() -> None:
    with pytest.raises(ValidationError):
        quantity_to_milli("0")


def test_format_quantity() -> None:
    assert format_quantity(1500) == "1.5"
    assert format_quantity(2000) == "2"
    assert format_quantity(250) == "0.25"


# --- ids ---------------------------------------------------------------------


def test_ids_are_unique_sortable_and_valid() -> None:
    ids = [new_id() for _ in range(2000)]
    assert len(set(ids)) == 2000
    assert ids == sorted(ids)
    assert all(len(i) == ID_LENGTH and is_valid_id(i) for i in ids)


def test_ids_are_monotonic_within_a_millisecond() -> None:
    a, b = new_id(now_ms=5_000_000_000_000), new_id(now_ms=5_000_000_000_000)
    assert a < b


def test_is_valid_id_rejects_garbage() -> None:
    assert not is_valid_id("short")
    assert not is_valid_id("!" * ID_LENGTH)


# --- time --------------------------------------------------------------------


def test_utc_string_and_offset_roundtrip() -> None:
    plus_two = timezone(timedelta(hours=2))
    moment = datetime(2026, 10, 10, 13, 35, tzinfo=plus_two)
    assert to_utc_string(moment) == "2026-10-10T11:35:00Z"
    assert offset_minutes(moment) == 120
    assert local_date("2026-10-10T23:30:00Z", 120) == date(2026, 10, 11)
    assert parse_utc_string("2026-10-10T11:35:00Z") == datetime(2026, 10, 10, 11, 35, tzinfo=UTC)


def test_naive_datetime_is_treated_as_utc() -> None:
    assert to_utc_string(datetime(2026, 1, 2, 3, 4, 5)) == "2026-01-02T03:04:05Z"
    assert offset_minutes(datetime(2026, 1, 2)) == 0


def test_bad_timestamp_rejected() -> None:
    with pytest.raises(ValidationError):
        parse_utc_string("2026-10-10 11:35")


def test_period_month() -> None:
    assert Period.month(2026, 2) == Period(date(2026, 2, 1), date(2026, 2, 28))
    assert Period.month(2026, 12) == Period(date(2026, 12, 1), date(2026, 12, 31))
    with pytest.raises(ValueError):
        Period(date(2026, 2, 2), date(2026, 2, 1))
