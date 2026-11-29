"""Money in integer minor units, plus the single place where rounding happens.

Rounding rule (AGENTS.md section 6.9): round-half-up on minor units. Banker's
rounding is never used. For negative numbers "half up" means half *away from
zero* (``Decimal.ROUND_HALF_UP``), so -2.5 -> -3 and 2.5 -> 3.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from blokkol.core.domain.errors import ValidationError

_ONE = Decimal(1)


def round_half_up(value: Decimal) -> int:
    """Round a Decimal to the nearest integer, ties away from zero."""
    return int(value.quantize(_ONE, rounding=ROUND_HALF_UP))


def div_round_half_up(numerator: int, denominator: int) -> int:
    """Integer division rounded half-up (ties away from zero), without floats."""
    if denominator == 0:
        raise ZeroDivisionError("denominator is zero")
    negative = (numerator < 0) != (denominator < 0)
    n, d = abs(numerator), abs(denominator)
    quotient, remainder = divmod(n, d)
    if remainder * 2 >= d:
        quotient += 1
    return -quotient if negative else quotient


def parse_decimal(text: str | int | Decimal, decimal_separator: str = ".") -> Decimal:
    """Parse user input such as ``"23.40"`` or ``"1.234,50"`` into a Decimal.

    Floats are rejected on purpose: they would smuggle binary rounding error in.
    """
    if isinstance(text, float):
        raise TypeError("floats are not accepted for money; pass a string, int or Decimal")
    if isinstance(text, Decimal):
        return text
    if isinstance(text, int):
        return Decimal(text)
    cleaned = text.strip().replace(" ", "").replace("\u00a0", "")
    thousands = "." if decimal_separator == "," else ","
    if thousands in cleaned:
        # A thousands separator is only accepted in well-formed groups of three, so
        # "2,0" is rejected instead of silently becoming 20.
        pattern = rf"^[+-]?\d{{1,3}}(\{thousands}\d{{3}})+(\{decimal_separator}\d+)?$"
        if not re.match(pattern, cleaned):
            raise ValidationError(f"not a valid number: {text!r}")
        cleaned = cleaned.replace(thousands, "")
    cleaned = cleaned.replace(decimal_separator, ".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        raise ValidationError(f"not a valid number: {text!r}") from None
    if not value.is_finite():
        raise ValidationError(f"not a valid number: {text!r}")
    return value


def to_minor(amount: str | int | Decimal, exponent: int, decimal_separator: str = ".") -> int:
    """Convert a major-unit amount (``"23.40"``) to minor units (``2340``)."""
    value = parse_decimal(amount, decimal_separator)
    return round_half_up(value.scaleb(exponent))


def from_minor(minor: int, exponent: int) -> Decimal:
    """Convert minor units to a Decimal in major units (display math only)."""
    return Decimal(minor).scaleb(-exponent)


def format_minor(minor: int, exponent: int, currency: str | None = None) -> str:
    """Format minor units for display, e.g. ``2340`` -> ``"23.40 EUR"``."""
    sign = "-" if minor < 0 else ""
    magnitude = abs(minor)
    if exponent == 0:
        text = str(magnitude)
    else:
        whole, frac = divmod(magnitude, 10**exponent)
        text = f"{whole}.{frac:0{exponent}d}"
    text = f"{sign}{text}"
    return f"{text} {currency}" if currency else text


@dataclass(frozen=True, slots=True)
class Money:
    """An amount in minor units tagged with an ISO-4217 code."""

    minor: int
    currency: str

    def _check(self, other: Money) -> None:
        if self.currency != other.currency:
            raise ValidationError(f"currency mismatch: {self.currency} vs {other.currency}")

    def __add__(self, other: Money) -> Money:
        self._check(other)
        return Money(self.minor + other.minor, self.currency)

    def __sub__(self, other: Money) -> Money:
        self._check(other)
        return Money(self.minor - other.minor, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.minor, self.currency)

    def scaled(self, numerator: int, denominator: int) -> Money:
        """Multiply by a rational factor, rounding half-up."""
        return Money(div_round_half_up(self.minor * numerator, denominator), self.currency)

    def format(self, exponent: int) -> str:
        return format_minor(self.minor, exponent, self.currency)
