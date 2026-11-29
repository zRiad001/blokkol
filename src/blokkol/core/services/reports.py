"""Read-only reporting.

* Only ``posted`` transactions count; scheduled ones are forecasts, not history.
* Transfers are excluded from income and spending unless ``include_transfers``.
* Amounts are never converted between currencies (the MVP has no FX conversion);
  every row is per currency.
* For ``group_by='category'``, an item without a category inherits its
  transaction's category at query time; whatever the items do not cover
  (adjustment, unallocated remainder) is attributed to the transaction category.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date

from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import (
    GROUP_BYS,
    GroupBy,
    GroupSummary,
    GroupTotals,
    Item,
    Period,
    PricePoint,
    SummaryReport,
    SummaryRow,
    Transaction,
    TxnFilter,
    VendorPrice,
)
from blokkol.core.domain.timeutil import local_date
from blokkol.core.ports import Repositories, UnitOfWorkFactory

_UNKNOWN_LABEL = "(none)"


@dataclass
class _Bucket:
    income: int = 0
    spending: int = 0
    transfer: int = 0
    txn_ids: set[str] = field(default_factory=set)

    def add(self, txn: Transaction, amount: int) -> None:
        if txn.direction == "in":
            self.income += amount
        elif txn.direction == "out":
            self.spending += amount
        else:
            self.transfer += amount
        self.txn_ids.add(txn.id)


class ReportService:
    def __init__(self, uow_factory: UnitOfWorkFactory) -> None:
        self._uow = uow_factory

    def summary(
        self, period: Period, group_by: GroupBy, include_transfers: bool = False
    ) -> SummaryReport:
        if group_by not in GROUP_BYS:
            raise ValidationError(f"cannot group by {group_by!r}")
        with self._uow() as r:
            txns = r.transactions.search(
                TxnFilter(date_from=period.start, date_to=period.end, status="posted"), limit=None
            )
            if not include_transfers:
                txns = [t for t in txns if t.direction != "transfer"]
            items_by_txn = (
                r.items.for_transactions([t.id for t in txns]) if group_by == "category" else {}
            )

            buckets: dict[tuple[str | None, str], _Bucket] = defaultdict(_Bucket)
            totals: dict[str, _Bucket] = defaultdict(_Bucket)
            for txn in txns:
                totals[txn.currency].add(txn, txn.amount_minor)
                for key, amount in self._allocate(txn, group_by, items_by_txn.get(txn.id, [])):
                    buckets[(key, txn.currency)].add(txn, amount)

            labeler = self._labeler(r, group_by)
            rows = [
                SummaryRow(
                    key=key,
                    label=labeler(key),
                    currency=currency,
                    income_minor=b.income,
                    spending_minor=b.spending,
                    transfer_minor=b.transfer,
                    transaction_count=len(b.txn_ids),
                )
                for (key, currency), b in buckets.items()
            ]
            rows.sort(key=lambda row: (row.currency, -row.spending_minor, row.label.lower()))
            total_rows = tuple(
                SummaryRow(
                    key=None,
                    label="TOTAL",
                    currency=currency,
                    income_minor=b.income,
                    spending_minor=b.spending,
                    transfer_minor=b.transfer,
                    transaction_count=len(b.txn_ids),
                )
                for currency, b in sorted(totals.items())
            )
            return SummaryReport(period, group_by, tuple(rows), total_rows)

    def product_price_history(self, product_id: str, since: date | None = None) -> list[PricePoint]:
        """Price paid per base unit (e.g. per kg) for every purchase, oldest first."""
        with self._uow() as r:
            if r.products.get(product_id) is None:
                raise NotFoundError(f"product not found: {product_id}")
            return r.prices.price_points(product_id, since)

    def cheapest_vendor_for(self, product_id: str, since: date) -> list[VendorPrice]:
        """Vendors ranked by their most recent price per base unit, cheapest first.

        Prices in different currencies are never mixed: rows sort by currency first.
        """
        points = self.product_price_history(product_id, since)
        grouped: dict[tuple[str | None, str, str], list[PricePoint]] = defaultdict(list)
        for point in points:
            grouped[(point.vendor_id, point.currency, point.base_unit)].append(point)
        result: list[VendorPrice] = []
        for (vendor_id, currency, base_unit), pts in grouped.items():
            latest = max(pts, key=lambda p: p.occurred_at)
            result.append(
                VendorPrice(
                    vendor_id=vendor_id,
                    vendor_name=latest.vendor_name or "(unknown vendor)",
                    currency=currency,
                    base_unit=base_unit,
                    latest_paid_minor_per_base_unit=latest.paid_minor_per_base_unit,
                    lowest_paid_minor_per_base_unit=min(p.paid_minor_per_base_unit for p in pts),
                    latest_at=latest.occurred_at,
                    samples=len(pts),
                )
            )
        result.sort(key=lambda v: (v.currency, v.latest_paid_minor_per_base_unit))
        return result

    def spending_in_group(self, group_id: str) -> GroupSummary:
        """Totals of posted, non-transfer transactions belonging to a group."""
        with self._uow() as r:
            group = r.groups.get(group_id)
            if group is None:
                raise NotFoundError(f"group not found: {group_id}")
            txns = r.transactions.search(TxnFilter(group_id=group_id, status="posted"), limit=None)
            per_currency: dict[str, _Bucket] = defaultdict(_Bucket)
            for txn in txns:
                if txn.direction != "transfer":
                    per_currency[txn.currency].add(txn, txn.amount_minor)
            totals = tuple(
                GroupTotals(currency, b.income, b.spending, len(b.txn_ids))
                for currency, b in sorted(per_currency.items())
            )
            return GroupSummary(group.id, group.name, totals)

    # ---------------------------------------------------------------- internals

    @staticmethod
    def _allocate(
        txn: Transaction, group_by: GroupBy, items: Sequence[Item]
    ) -> list[tuple[str | None, int]]:
        if group_by == "vendor":
            return [(txn.vendor_id, txn.amount_minor)]
        if group_by == "group":
            return [(txn.group_id, txn.amount_minor)]
        if group_by == "month":
            return [
                (local_date(txn.occurred_at, txn.tz_offset_min).strftime("%Y-%m"), txn.amount_minor)
            ]
        # category: items first, then the remainder on the transaction category
        parts: list[tuple[str | None, int]] = [
            (item.category_id or txn.category_id, item.line_total_minor) for item in items
        ]
        remainder = txn.amount_minor - sum(item.line_total_minor for item in items)
        if remainder != 0 or not items:
            parts.append((txn.category_id, remainder))
        return parts

    @staticmethod
    def _labeler(r: Repositories, group_by: GroupBy) -> Callable[[str | None], str]:
        def label(key: str | None) -> str:
            if key is None:
                return _UNKNOWN_LABEL
            if group_by == "month":
                return key
            name: str | None = None
            if group_by == "category":
                found = r.categories.get(key, include_deleted=True)
                name = found.name if found else None
            elif group_by == "vendor":
                vendor = r.vendors.get(key, include_deleted=True)
                name = vendor.name if vendor else None
            else:
                group = r.groups.get(key, include_deleted=True)
                name = group.name if group else None
            return name if name is not None else key

        return label
