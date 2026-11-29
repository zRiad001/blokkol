from __future__ import annotations

from decimal import Decimal

import pytest

from blokkol.core.domain.errors import ValidationError
from blokkol.core.domain.money import (
    Money,
    div_round_half_up,
    format_minor,
    from_minor,
    parse_decimal,
    round_half_up,
    to_minor,
)


@pytest.mark.parametrize(
    ("amount", "exponent", "expected"),
    [
        ("23.40", 2, 2340),
        ("0.01", 2, 1),
        ("0", 2, 0),
        ("1000", 0, 1000),  # JPY
        ("1000.4", 0, 1000),
        ("1000.5", 0, 1001),  # half-up for a 0-exponent currency
        ("0.005", 2, 1),  # half-up edge
        ("0.004", 2, 0),
        ("2.675", 2, 268),  # float would give 2.67; Decimal path is exact
        ("-0.005", 2, -1),  # ties go away from zero
        ("12345678901234.56", 2, 1234567890123456),  # large amount
        (5, 2, 500),
        (Decimal("1.999"), 2, 200),
    ],
)
def test_to_minor(amount: str | int | Decimal, exponent: int, expected: int) -> None:
    assert to_minor(amount, exponent) == expected


def test_floats_are_rejected() -> None:
    with pytest.raises(TypeError):
        to_minor(23.4, 2)  # type: ignore[arg-type]


def test_decimal_comma_input() -> None:
    assert to_minor("1.234,50", 2, decimal_separator=",") == 123450
    assert to_minor("1,234.50", 2) == 123450


@pytest.mark.parametrize("bad", ["abc", "", "1.2.3", "NaN", "inf"])
def test_invalid_numbers(bad: str) -> None:
    with pytest.raises(ValidationError):
        parse_decimal(bad)


def test_bankers_rounding_is_not_used() -> None:
    # Banker's rounding would turn both 0.5 and 2.5 into the even neighbour.
    assert round_half_up(Decimal("0.5")) == 1
    assert round_half_up(Decimal("1.5")) == 2
    assert round_half_up(Decimal("2.5")) == 3
    assert round_half_up(Decimal("3.5")) == 4


@pytest.mark.parametrize(
    ("n", "d", "expected"),
    [(1, 2, 1), (1, 3, 0), (2, 3, 1), (5, 2, 3), (-5, 2, -3), (5, -2, -3), (-1, 3, 0), (7, 7, 1)],
)
def test_div_round_half_up(n: int, d: int, expected: int) -> None:
    assert div_round_half_up(n, d) == expected


def test_div_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        div_round_half_up(1, 0)


@pytest.mark.parametrize(
    ("minor", "exponent", "currency", "text"),
    [
        (2340, 2, "EUR", "23.40 EUR"),
        (5, 2, None, "0.05"),
        (-5, 2, None, "-0.05"),
        (1000, 0, "JPY", "1000 JPY"),
        (0, 2, None, "0.00"),
    ],
)
def test_format_minor(minor: int, exponent: int, currency: str | None, text: str) -> None:
    assert format_minor(minor, exponent, currency) == text


def test_from_minor_roundtrip() -> None:
    assert from_minor(2340, 2) == Decimal("23.40")
    assert from_minor(1000, 0) == Decimal(1000)


def test_money_arithmetic_and_currency_guard() -> None:
    a, b = Money(150, "EUR"), Money(50, "EUR")
    assert a + b == Money(200, "EUR")
    assert a - b == Money(100, "EUR")
    assert -a == Money(-150, "EUR")
    assert a.scaled(1, 3) == Money(50, "EUR")
    assert Money(5, "EUR").scaled(1, 2) == Money(3, "EUR")
    with pytest.raises(ValidationError):
        a + Money(1, "USD")
