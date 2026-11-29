"""Domain models: frozen dataclasses. Mutation happens by building new objects."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Final, Literal

Direction = Literal["in", "out", "transfer"]
Status = Literal["posted", "scheduled"]
AccountKind = Literal["cash", "bank", "card", "wallet", "other"]
GroupBy = Literal["category", "vendor", "group", "month"]

DIRECTIONS: Final = ("in", "out", "transfer")
STATUSES: Final = ("posted", "scheduled")
ACCOUNT_KINDS: Final = ("cash", "bank", "card", "wallet", "other")
GROUP_BYS: Final = ("category", "vendor", "group", "month")


class _Unset(Enum):
    UNSET = "UNSET"


UNSET: Final = _Unset.UNSET
"""Sentinel for patches: a field left as ``UNSET`` is not touched (``None`` clears it)."""


def changes_of(patch: object) -> dict[str, Any]:
    """The fields of a patch dataclass that were explicitly set."""
    if not dataclasses.is_dataclass(patch) or isinstance(patch, type):
        raise TypeError("patch must be a dataclass instance")
    return {
        f.name: getattr(patch, f.name)
        for f in dataclasses.fields(patch)
        if getattr(patch, f.name) is not UNSET
    }


# --- reference data ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Currency:
    code: str
    exponent: int


@dataclass(frozen=True, slots=True)
class Unit:
    code: str
    base_unit: str
    factor: Decimal


@dataclass(frozen=True, slots=True)
class Account:
    id: str
    name: str
    kind: AccountKind
    currency: str
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Vendor:
    id: str
    name: str
    kind: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Category:
    id: str
    name: str
    parent_id: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Group:
    """A "part of something": trip, renovation, event."""

    id: str
    name: str
    kind: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Tag:
    id: str
    name: str
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Product:
    id: str
    name: str
    brand: str | None
    default_category_id: str | None
    base_unit: str
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Recurrence:
    id: str
    rrule: str
    starts_on: date
    ends_on: date | None
    expected_amount_minor: int | None
    currency: str | None
    label: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class Attachment:
    id: str
    transaction_id: str
    rel_path: str
    kind: str | None
    created_at: str
    deleted_at: str | None = None


@dataclass(frozen=True, slots=True)
class FxRate:
    on_date: date
    from_ccy: str
    to_ccy: str
    rate: float


# --- transactions and items --------------------------------------------------


@dataclass(frozen=True, slots=True)
class Transaction:
    id: str
    account_id: str
    direction: Direction
    status: Status
    occurred_at: str
    tz_offset_min: int
    amount_minor: int
    currency: str
    adjustment_minor: int
    method: str | None
    vendor_id: str | None
    category_id: str | None
    group_id: str | None
    recurrence_id: str | None
    transfer_account_id: str | None
    note: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None
    tag_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Item:
    id: str
    transaction_id: str
    position: int
    name: str
    product_id: str | None
    category_id: str | None
    item_type: str | None
    quantity_milli: int
    unit: str | None
    list_price_minor: int
    discount_minor: int
    line_total_minor: int
    note: str | None
    created_at: str
    updated_at: str
    deleted_at: str | None = None
    tag_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NewTransaction:
    """Input for ``add_transaction``. ``currency`` defaults to the account's."""

    account_id: str
    direction: Direction
    amount_minor: int
    occurred_at: datetime
    currency: str | None = None
    adjustment_minor: int = 0
    method: str | None = None
    vendor_id: str | None = None
    category_id: str | None = None
    group_id: str | None = None
    recurrence_id: str | None = None
    transfer_account_id: str | None = None
    note: str | None = None
    status: Status = "posted"
    tag_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class NewItem:
    """Input for adding an item. ``line_total_minor`` is always derived."""

    name: str
    list_price_minor: int
    quantity_milli: int = 1000
    unit: str | None = None
    discount_minor: int = 0
    product_id: str | None = None
    category_id: str | None = None
    item_type: str | None = None
    note: str | None = None
    tag_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ItemDraft:
    """One row of an item editor: an existing item (``item_id``) or a new one (``None``)."""

    item: NewItem
    item_id: str | None = None


@dataclass(frozen=True, slots=True)
class TransactionPatch:
    account_id: str | _Unset = UNSET
    direction: Direction | _Unset = UNSET
    status: Status | _Unset = UNSET
    occurred_at: datetime | _Unset = UNSET
    amount_minor: int | _Unset = UNSET
    currency: str | _Unset = UNSET
    adjustment_minor: int | _Unset = UNSET
    method: str | _Unset | None = UNSET
    vendor_id: str | _Unset | None = UNSET
    category_id: str | _Unset | None = UNSET
    group_id: str | _Unset | None = UNSET
    transfer_account_id: str | _Unset | None = UNSET
    note: str | _Unset | None = UNSET
    tag_ids: tuple[str, ...] | _Unset = UNSET


@dataclass(frozen=True, slots=True)
class ItemPatch:
    name: str | _Unset = UNSET
    quantity_milli: int | _Unset = UNSET
    unit: str | _Unset | None = UNSET
    list_price_minor: int | _Unset = UNSET
    discount_minor: int | _Unset = UNSET
    product_id: str | _Unset | None = UNSET
    category_id: str | _Unset | None = UNSET
    item_type: str | _Unset | None = UNSET
    note: str | _Unset | None = UNSET
    position: int | _Unset = UNSET
    tag_ids: tuple[str, ...] | _Unset = UNSET


@dataclass(frozen=True, slots=True)
class TransactionWithItems:
    transaction: Transaction
    items: tuple[Item, ...]


@dataclass(frozen=True, slots=True)
class ReconcileReport:
    """``difference_minor = amount - adjustment - sum(items)``; 0 means fully allocated."""

    transaction_id: str
    currency: str
    amount_minor: int
    adjustment_minor: int
    items_total_minor: int
    item_count: int
    difference_minor: int

    @property
    def is_reconciled(self) -> bool:
        """A transaction without items is valid by definition (items are optional)."""
        return self.item_count == 0 or self.difference_minor == 0


@dataclass(frozen=True, slots=True)
class TxnFilter:
    """Search filter. Dates are inclusive local calendar dates."""

    date_from: date | None = None
    date_to: date | None = None
    direction: Direction | None = None
    account_id: str | None = None
    vendor_id: str | None = None
    category_id: str | None = None  # includes descendants, matches items too
    group_id: str | None = None
    tag_id: str | None = None
    min_amount_minor: int | None = None
    max_amount_minor: int | None = None
    text: str | None = None  # matches note and item names
    status: Status | None = None


# --- reports ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Period:
    """Inclusive date range."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.start > self.end:
            raise ValueError("period start is after its end")

    @classmethod
    def month(cls, year: int, month: int) -> Period:
        first = date(year, month, 1)
        nxt = date(year + (month == 12), month % 12 + 1, 1)
        return cls(first, date.fromordinal(nxt.toordinal() - 1))


@dataclass(frozen=True, slots=True)
class SummaryRow:
    key: str | None
    label: str
    currency: str
    income_minor: int
    spending_minor: int
    transfer_minor: int
    transaction_count: int

    @property
    def net_minor(self) -> int:
        return self.income_minor - self.spending_minor


@dataclass(frozen=True, slots=True)
class SummaryReport:
    period: Period
    group_by: GroupBy
    rows: tuple[SummaryRow, ...]
    totals: tuple[SummaryRow, ...]  # one per currency


@dataclass(frozen=True, slots=True)
class PricePoint:
    item_id: str
    transaction_id: str
    occurred_at: str
    vendor_id: str | None
    vendor_name: str | None
    currency: str
    base_unit: str
    paid_minor_per_base_unit: float
    list_minor_per_base_unit: float
    line_total_minor: int
    base_quantity: float


@dataclass(frozen=True, slots=True)
class VendorPrice:
    vendor_id: str | None
    vendor_name: str
    currency: str
    base_unit: str
    latest_paid_minor_per_base_unit: float
    lowest_paid_minor_per_base_unit: float
    latest_at: str
    samples: int


@dataclass(frozen=True, slots=True)
class GroupTotals:
    currency: str
    income_minor: int
    spending_minor: int
    transaction_count: int


@dataclass(frozen=True, slots=True)
class GroupSummary:
    group_id: str
    name: str
    totals: tuple[GroupTotals, ...]


@dataclass(frozen=True, slots=True)
class ImportResult:
    imported: int
    skipped_duplicates: int
    transaction_ids: tuple[str, ...] = ()
    errors: tuple[str, ...] = field(default_factory=tuple)
