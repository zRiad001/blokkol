"""Transaction and item use-cases.

Invariants enforced here (AGENTS.md section 6):

* Items are optional; zero items is valid.
* ``add_transaction`` with items must reconcile exactly:
  ``sum(item.line_total) + adjustment == amount``.
* ``add_item`` / ``update_item`` / ``update_transaction`` may leave a transaction
  *under*-allocated (a transient state while a receipt is being keyed in) but
  raise ``ReconciliationError`` if items + adjustment would exceed the amount.
* ``line_total_minor`` is always derived (``list - discount``), never trusted.
* Items inherit the transaction currency; there is no per-item currency.
* Transfers need a different destination account and are not income or spending.
* A unit must exist, and must belong to the same family as the product's base unit.
* Deleting a transaction soft-deletes its items too.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime

from blokkol.core.domain.errors import (
    NotFoundError,
    ReconciliationError,
    UnitMismatchError,
    ValidationError,
)
from blokkol.core.domain.models import (
    DIRECTIONS,
    STATUSES,
    UNSET,
    Item,
    ItemDraft,
    ItemPatch,
    NewItem,
    NewTransaction,
    ReconcileReport,
    Transaction,
    TransactionPatch,
    TransactionWithItems,
    TxnFilter,
    changes_of,
)
from blokkol.core.domain.reconcile import line_total, reconcile_difference
from blokkol.core.domain.timeutil import offset_minutes, to_utc_string, utc_now
from blokkol.core.ids import new_id
from blokkol.core.ports import Repositories, UnitOfWorkFactory

UNALLOCATED_NAME = "Other / unallocated"


class TransactionService:
    """Add, edit, delete and search transactions and their items."""

    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Callable[[], datetime] = utc_now,
        id_factory: Callable[[], str] = new_id,
    ) -> None:
        self._uow = uow_factory
        self._clock = clock
        self._new_id = id_factory

    # ------------------------------------------------------------------ writes

    def add_transaction(
        self, new: NewTransaction, items: Sequence[NewItem] = (), *, require_exact: bool = True
    ) -> Transaction:
        """Create a transaction, optionally with items.

        By default items must reconcile exactly. ``require_exact=False`` (used by editors
        that show a live reconcile indicator) only refuses over-allocation.
        """
        now = self._now()
        with self._uow() as r:
            account = r.accounts.get(new.account_id)
            if account is None:
                raise NotFoundError(f"account not found: {new.account_id}")
            txn = Transaction(
                id=self._new_id(),
                account_id=new.account_id,
                direction=new.direction,
                status=new.status,
                occurred_at=to_utc_string(new.occurred_at),
                tz_offset_min=offset_minutes(new.occurred_at),
                amount_minor=new.amount_minor,
                currency=new.currency or account.currency,
                adjustment_minor=new.adjustment_minor,
                method=new.method,
                vendor_id=new.vendor_id,
                category_id=new.category_id,
                group_id=new.group_id,
                recurrence_id=new.recurrence_id,
                transfer_account_id=new.transfer_account_id,
                note=new.note,
                created_at=now,
                updated_at=now,
                tag_ids=tuple(dict.fromkeys(new.tag_ids)),
            )
            self._validate_transaction(r, txn)
            built = [
                self._build_item(r, txn, item, position, now) for position, item in enumerate(items)
            ]
            if built:
                difference = reconcile_difference(
                    txn.amount_minor, txn.adjustment_minor, (i.line_total_minor for i in built)
                )
                if difference < 0 or (require_exact and difference != 0):
                    raise ReconciliationError(
                        f"items ({_sum_items(built)}) plus adjustment ({txn.adjustment_minor}) "
                        f"must equal the amount ({txn.amount_minor}); off by {difference}",
                        difference,
                    )
            r.transactions.add(txn)
            r.transactions.set_tags(txn.id, txn.tag_ids)
            for item in built:
                r.items.add(item)
                r.items.set_tags(item.id, item.tag_ids)
            return txn

    def update_transaction(self, txn_id: str, patch: TransactionPatch) -> Transaction:
        """Apply a patch. Re-validates everything and refuses to over-allocate items."""
        with self._uow() as r:
            current = self._require_transaction(r, txn_id)
            txn = self._apply_patch(current, patch)
            txn = replace(txn, updated_at=self._now())
            self._validate_transaction(r, txn)
            items = r.items.for_transaction(txn.id)
            if items:
                self._check_not_over_allocated(txn, _sum_items(items))
            r.transactions.update(txn)
            if txn.tag_ids != current.tag_ids:
                r.transactions.set_tags(txn.id, txn.tag_ids)
            return txn

    def delete_transaction(self, txn_id: str) -> None:
        """Soft-delete a transaction and cascade to its items."""
        with self._uow() as r:
            self._require_transaction(r, txn_id)
            now = self._now()
            r.items.soft_delete_for_transaction(txn_id, now)
            r.transactions.soft_delete(txn_id, now)

    def add_item(self, txn_id: str, new: NewItem) -> Item:
        """Append an item. May leave the transaction under-allocated, never over."""
        now = self._now()
        with self._uow() as r:
            txn = self._require_transaction(r, txn_id)
            item = self._build_item(r, txn, new, r.items.next_position(txn_id), now)
            existing = r.items.for_transaction(txn_id)
            self._check_not_over_allocated(txn, _sum_items(existing) + item.line_total_minor)
            r.items.add(item)
            r.items.set_tags(item.id, item.tag_ids)
            self._touch(r, txn, now)
            return item

    def update_item(self, item_id: str, patch: ItemPatch) -> Item:
        with self._uow() as r:
            current = self._require_item(r, item_id)
            txn = self._require_transaction(r, current.transaction_id)
            now = self._now()
            changes = changes_of(patch)
            item = replace(current, **changes, updated_at=now)
            item = replace(
                item, line_total_minor=line_total(item.list_price_minor, item.discount_minor)
            )
            self._validate_item(r, item)
            others = [i for i in r.items.for_transaction(txn.id) if i.id != item.id]
            self._check_not_over_allocated(txn, _sum_items(others) + item.line_total_minor)
            r.items.update(item)
            if item.tag_ids != current.tag_ids:
                r.items.set_tags(item.id, item.tag_ids)
            self._touch(r, txn, now)
            return item

    def remove_item(self, item_id: str) -> None:
        with self._uow() as r:
            item = self._require_item(r, item_id)
            txn = self._require_transaction(r, item.transaction_id)
            now = self._now()
            r.items.soft_delete(item_id, now)
            self._touch(r, txn, now)

    def save_items(
        self,
        txn_id: str,
        drafts: Sequence[ItemDraft],
        patch: TransactionPatch | None = None,
    ) -> TransactionWithItems:
        """Atomically apply an optional patch and make the items match ``drafts``.

        Drafts with an ``item_id`` update that item, drafts without one are added, and
        existing items not mentioned are removed. Row order becomes item position. As
        with incremental writes the result may be under-allocated but never
        over-allocated, and the whole call rolls back on any error.
        """
        with self._uow() as r:
            current = self._require_transaction(r, txn_id)
            now = self._now()
            txn = current
            if patch is not None:
                txn = replace(self._apply_patch(current, patch), updated_at=now)
                self._validate_transaction(r, txn)
            existing = {i.id: i for i in r.items.for_transaction(txn_id)}
            mentioned = {d.item_id for d in drafts if d.item_id is not None}
            unknown = mentioned - existing.keys()
            if unknown:
                raise NotFoundError(f"item not found: {sorted(unknown)[0]}")
            for item_id in existing.keys() - mentioned:
                r.items.soft_delete(item_id, now)
            saved: list[Item] = []
            for position, draft in enumerate(drafts):
                built = self._build_item(r, txn, draft.item, position, now)
                if draft.item_id is None:
                    r.items.add(built)
                else:
                    built = replace(
                        built,
                        id=draft.item_id,
                        created_at=existing[draft.item_id].created_at,
                    )
                    r.items.update(built)
                r.items.set_tags(built.id, built.tag_ids)
                saved.append(built)
            self._check_not_over_allocated(txn, _sum_items(saved))
            txn = replace(txn, updated_at=now)
            r.transactions.update(txn)
            if txn.tag_ids != current.tag_ids:
                r.transactions.set_tags(txn.id, txn.tag_ids)
            return TransactionWithItems(txn, tuple(saved))

    def add_unallocated_item(self, txn_id: str) -> Item:
        """Close the gap with a plain "Other / unallocated" item for the remainder."""
        with self._uow() as r:
            txn = self._require_transaction(r, txn_id)
            report = self._report(txn, r.items.for_transaction(txn_id))
            if report.difference_minor < 0:
                raise ReconciliationError(
                    f"items exceed the amount by {-report.difference_minor}",
                    report.difference_minor,
                )
            if report.difference_minor == 0:
                raise ValidationError("nothing to allocate: the transaction is already reconciled")
            now = self._now()
            item = self._build_item(
                r,
                txn,
                NewItem(name=UNALLOCATED_NAME, list_price_minor=report.difference_minor),
                r.items.next_position(txn_id),
                now,
            )
            r.items.add(item)
            self._touch(r, txn, now)
            return item

    # ------------------------------------------------------------------- reads

    def get(self, txn_id: str) -> TransactionWithItems:
        with self._uow() as r:
            txn = self._require_transaction(r, txn_id)
            return TransactionWithItems(txn, tuple(r.items.for_transaction(txn_id)))

    def search(
        self, filters: TxnFilter | None = None, limit: int | None = 100, offset: int = 0
    ) -> list[Transaction]:
        with self._uow() as r:
            return r.transactions.search(filters or TxnFilter(), limit, offset)

    def reconcile_report(self, txn_id: str) -> ReconcileReport:
        with self._uow() as r:
            txn = self._require_transaction(r, txn_id)
            return self._report(txn, r.items.for_transaction(txn_id))

    # ----------------------------------------------------------------- helpers

    def _now(self) -> str:
        return to_utc_string(self._clock())

    def _touch(self, r: Repositories, txn: Transaction, now: str) -> None:
        r.transactions.update(replace(txn, updated_at=now))

    @staticmethod
    def _report(txn: Transaction, items: Sequence[Item]) -> ReconcileReport:
        total = _sum_items(items)
        return ReconcileReport(
            transaction_id=txn.id,
            currency=txn.currency,
            amount_minor=txn.amount_minor,
            adjustment_minor=txn.adjustment_minor,
            items_total_minor=total,
            item_count=len(items),
            difference_minor=reconcile_difference(
                txn.amount_minor, txn.adjustment_minor, (i.line_total_minor for i in items)
            ),
        )

    @staticmethod
    def _check_not_over_allocated(txn: Transaction, items_total: int) -> None:
        difference = reconcile_difference(txn.amount_minor, txn.adjustment_minor, [items_total])
        if difference < 0:
            raise ReconciliationError(
                f"items ({items_total}) plus adjustment ({txn.adjustment_minor}) "
                f"exceed the amount ({txn.amount_minor}) by {-difference}",
                difference,
            )

    @staticmethod
    def _require_transaction(r: Repositories, txn_id: str) -> Transaction:
        txn = r.transactions.get(txn_id)
        if txn is None:
            raise NotFoundError(f"transaction not found: {txn_id}")
        return txn

    @staticmethod
    def _require_item(r: Repositories, item_id: str) -> Item:
        item = r.items.get(item_id)
        if item is None:
            raise NotFoundError(f"item not found: {item_id}")
        return item

    @staticmethod
    def _apply_patch(txn: Transaction, patch: TransactionPatch) -> Transaction:
        changes = changes_of(patch)
        occurred = changes.pop("occurred_at", UNSET)
        if occurred is not UNSET:
            changes["occurred_at"] = to_utc_string(occurred)
            changes["tz_offset_min"] = offset_minutes(occurred)
        if "tag_ids" in changes:
            changes["tag_ids"] = tuple(dict.fromkeys(changes["tag_ids"]))
        return replace(txn, **changes)

    # -------------------------------------------------------------- validation

    def _validate_transaction(self, r: Repositories, txn: Transaction) -> None:
        if txn.direction not in DIRECTIONS:
            raise ValidationError(f"invalid direction: {txn.direction!r}")
        if txn.status not in STATUSES:
            raise ValidationError(f"invalid status: {txn.status!r}")
        if txn.amount_minor < 0:
            raise ValidationError("amount must not be negative; use the direction instead")
        if r.accounts.get(txn.account_id) is None:
            raise NotFoundError(f"account not found: {txn.account_id}")
        if r.currencies.get(txn.currency) is None:
            raise ValidationError(f"unknown currency: {txn.currency}")
        if txn.direction == "transfer":
            if txn.transfer_account_id is None:
                raise ValidationError("a transfer needs a destination account")
            if txn.transfer_account_id == txn.account_id:
                raise ValidationError("a transfer must go to a different account")
            if r.accounts.get(txn.transfer_account_id) is None:
                raise NotFoundError(f"account not found: {txn.transfer_account_id}")
        elif txn.transfer_account_id is not None:
            raise ValidationError("only transfers may have a destination account")
        if txn.vendor_id is not None and r.vendors.get(txn.vendor_id) is None:
            raise NotFoundError(f"vendor not found: {txn.vendor_id}")
        if txn.category_id is not None and r.categories.get(txn.category_id) is None:
            raise NotFoundError(f"category not found: {txn.category_id}")
        if txn.group_id is not None and r.groups.get(txn.group_id) is None:
            raise NotFoundError(f"group not found: {txn.group_id}")
        if txn.recurrence_id is not None and r.recurrences.get(txn.recurrence_id) is None:
            raise NotFoundError(f"recurrence not found: {txn.recurrence_id}")
        for tag_id in txn.tag_ids:
            if r.tags.get(tag_id) is None:
                raise NotFoundError(f"tag not found: {tag_id}")

    def _build_item(
        self, r: Repositories, txn: Transaction, new: NewItem, position: int, now: str
    ) -> Item:
        item = Item(
            id=self._new_id(),
            transaction_id=txn.id,
            position=position,
            name=new.name.strip(),
            product_id=new.product_id,
            category_id=new.category_id,
            item_type=new.item_type,
            quantity_milli=new.quantity_milli,
            unit=new.unit,
            list_price_minor=new.list_price_minor,
            discount_minor=new.discount_minor,
            line_total_minor=line_total(new.list_price_minor, new.discount_minor),
            note=new.note,
            created_at=now,
            updated_at=now,
            tag_ids=tuple(dict.fromkeys(new.tag_ids)),
        )
        self._validate_item(r, item)
        return item

    @staticmethod
    def _validate_item(r: Repositories, item: Item) -> None:
        if not item.name.strip():
            raise ValidationError("item name must not be empty")
        if item.quantity_milli <= 0:
            raise ValidationError("item quantity must be greater than zero")
        if item.list_price_minor < 0:
            raise ValidationError("list price must not be negative")
        if item.discount_minor < 0:
            raise ValidationError("discount must not be negative")
        if item.discount_minor > item.list_price_minor:
            raise ValidationError("discount cannot exceed the list price")
        unit = None
        if item.unit is not None:
            unit = r.units.get(item.unit)
            if unit is None:
                raise ValidationError(f"unknown unit: {item.unit!r}")
        if item.product_id is not None:
            product = r.products.get(item.product_id)
            if product is None:
                raise NotFoundError(f"product not found: {item.product_id}")
            if unit is not None and unit.base_unit != product.base_unit:
                raise UnitMismatchError(
                    f"unit {unit.code!r} measures {unit.base_unit!r} but product "
                    f"{product.name!r} is counted in {product.base_unit!r}"
                )
        if item.category_id is not None and r.categories.get(item.category_id) is None:
            raise NotFoundError(f"category not found: {item.category_id}")
        for tag_id in item.tag_ids:
            if r.tags.get(tag_id) is None:
                raise NotFoundError(f"tag not found: {tag_id}")


def _sum_items(items: Sequence[Item]) -> int:
    return sum(i.line_total_minor for i in items)
