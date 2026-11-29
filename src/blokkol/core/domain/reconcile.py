"""Pure reconciliation arithmetic, shared by services and UIs (live indicators).

``difference = amount - adjustment - sum(line totals)``: positive means part of the
amount is not yet allocated to items, negative means items exceed it.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Literal

ReconcileState = Literal["no_items", "balanced", "under", "over"]


def line_total(list_price_minor: int, discount_minor: int = 0) -> int:
    """What was actually paid for a line: list price minus discount."""
    return list_price_minor - discount_minor


def reconcile_difference(
    amount_minor: int, adjustment_minor: int, line_totals: Iterable[int]
) -> int:
    return amount_minor - adjustment_minor - sum(line_totals)


def reconcile_state(
    amount_minor: int, adjustment_minor: int, line_totals: Iterable[int]
) -> ReconcileState:
    totals = list(line_totals)
    if not totals:
        return "no_items"
    difference = reconcile_difference(amount_minor, adjustment_minor, totals)
    if difference == 0:
        return "balanced"
    return "under" if difference > 0 else "over"
