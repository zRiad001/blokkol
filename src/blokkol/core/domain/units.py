"""Unit conversion and price-per-base-unit math (display / comparison only).

Stored quantities are integer thousandths (``quantity_milli``): 1.5 kg is 1500
with unit ``kg``; 1500 g is 1_500_000 with unit ``g``.
"""

from __future__ import annotations

from decimal import Decimal

from blokkol.core.domain.errors import ValidationError
from blokkol.core.domain.money import parse_decimal, round_half_up

_THOUSAND = Decimal(1000)


def quantity_to_milli(quantity: str | int | Decimal) -> int:
    """Convert a user quantity (``"1.5"``) to integer thousandths (``1500``)."""
    milli = round_half_up(parse_decimal(quantity).scaleb(3))
    if milli <= 0:
        raise ValidationError("quantity must be greater than zero")
    return milli


def milli_to_quantity(quantity_milli: int) -> Decimal:
    return Decimal(quantity_milli) / _THOUSAND


def format_quantity(quantity_milli: int) -> str:
    """``1500`` -> ``"1.5"``, ``2000`` -> ``"2"``."""
    text = format(milli_to_quantity(quantity_milli).normalize(), "f")
    return text


def base_quantity(quantity_milli: int, factor: Decimal) -> Decimal:
    """Quantity expressed in the unit's base unit (1500 g -> 1.5 kg)."""
    return milli_to_quantity(quantity_milli) * factor


def price_per_base_unit(line_total_minor: int, quantity_milli: int, factor: Decimal) -> Decimal:
    """Unrounded minor units per one base unit (e.g. cents per kg)."""
    base = base_quantity(quantity_milli, factor)
    if base <= 0:
        raise ValidationError("base quantity must be greater than zero")
    return Decimal(line_total_minor) / base


def price_per_base_unit_minor(line_total_minor: int, quantity_milli: int, factor: Decimal) -> int:
    """Same as :func:`price_per_base_unit`, rounded half-up to whole minor units."""
    return round_half_up(price_per_base_unit(line_total_minor, quantity_milli, factor))


def same_family(unit_base: str, product_base: str) -> bool:
    """Whether a unit's base unit is compatible with a product's base unit."""
    return unit_base == product_base
