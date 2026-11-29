"""Repository interfaces (ports). Adapters implement them; services depend only on these.

Repositories only persist and query. They contain no business rules. Every
``get``/``list``/``search`` excludes soft-deleted rows unless told otherwise.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date
from types import TracebackType
from typing import Protocol, TypeVar

from blokkol.core.domain.models import (
    Account,
    Attachment,
    Category,
    Currency,
    FxRate,
    Group,
    Item,
    PricePoint,
    Product,
    Recurrence,
    Tag,
    Transaction,
    TxnFilter,
    Unit,
    Vendor,
)

T = TypeVar("T")


class EntityRepository(Protocol[T]):
    def add(self, entity: T) -> None: ...

    def get(self, entity_id: str, include_deleted: bool = False) -> T | None: ...

    def update(self, entity: T) -> None: ...

    def soft_delete(self, entity_id: str, deleted_at: str) -> None: ...

    def list(
        self, *, text: str | None = None, include_deleted: bool = False, limit: int | None = None
    ) -> list[T]: ...


class NamedRepository(EntityRepository[T], Protocol[T]):
    def find_by_name(self, name: str) -> T | None:
        """Case-insensitive exact match among non-deleted rows."""
        ...


class CategoryRepository(EntityRepository[Category], Protocol):
    def find_child(self, name: str, parent_id: str | None) -> Category | None: ...


class CurrencyRepository(Protocol):
    def add(self, currency: Currency) -> None: ...

    def get(self, code: str) -> Currency | None: ...

    def list(self) -> list[Currency]: ...


class UnitRepository(Protocol):
    def add(self, unit: Unit) -> None: ...

    def get(self, code: str) -> Unit | None: ...

    def list(self) -> list[Unit]: ...


class TransactionRepository(Protocol):
    def add(self, txn: Transaction) -> None: ...

    def get(self, txn_id: str, include_deleted: bool = False) -> Transaction | None: ...

    def update(self, txn: Transaction) -> None: ...

    def soft_delete(self, txn_id: str, deleted_at: str) -> None: ...

    def set_tags(self, txn_id: str, tag_ids: Sequence[str]) -> None: ...

    def search(
        self, filters: TxnFilter, limit: int | None = 100, offset: int = 0
    ) -> list[Transaction]: ...

    def recurrence_dates(self, recurrence_id: str) -> set[date]:
        """Local dates of every transaction of a recurrence, soft-deleted ones included."""
        ...

    def first_for_recurrence(self, recurrence_id: str) -> Transaction | None:
        """The earliest-created transaction of a recurrence (the template), deleted or not."""
        ...


class ItemRepository(Protocol):
    def add(self, item: Item) -> None: ...

    def get(self, item_id: str, include_deleted: bool = False) -> Item | None: ...

    def update(self, item: Item) -> None: ...

    def soft_delete(self, item_id: str, deleted_at: str) -> None: ...

    def soft_delete_for_transaction(self, txn_id: str, deleted_at: str) -> None: ...

    def for_transaction(self, txn_id: str) -> list[Item]: ...

    def for_transactions(self, txn_ids: Sequence[str]) -> dict[str, list[Item]]: ...

    def set_tags(self, item_id: str, tag_ids: Sequence[str]) -> None: ...

    def next_position(self, txn_id: str) -> int: ...


class AttachmentRepository(Protocol):
    def add(self, attachment: Attachment) -> None: ...

    def get(self, attachment_id: str, include_deleted: bool = False) -> Attachment | None: ...

    def for_transaction(self, txn_id: str) -> list[Attachment]: ...

    def soft_delete(self, attachment_id: str, deleted_at: str) -> None: ...


class FxRateRepository(Protocol):
    def set(self, rate: FxRate) -> None: ...

    def get(self, on_date: date, from_ccy: str, to_ccy: str) -> FxRate | None: ...


class PriceRepository(Protocol):
    def price_points(self, product_id: str, since: date | None = None) -> list[PricePoint]:
        """Rows of ``v_item_unit_price`` for a product, oldest first."""
        ...


class Repositories(Protocol):
    """Everything a service can reach inside one unit of work."""

    @property
    def currencies(self) -> CurrencyRepository: ...

    @property
    def units(self) -> UnitRepository: ...

    @property
    def accounts(self) -> NamedRepository[Account]: ...

    @property
    def vendors(self) -> NamedRepository[Vendor]: ...

    @property
    def categories(self) -> CategoryRepository: ...

    @property
    def groups(self) -> NamedRepository[Group]: ...

    @property
    def tags(self) -> NamedRepository[Tag]: ...

    @property
    def products(self) -> NamedRepository[Product]: ...

    @property
    def recurrences(self) -> EntityRepository[Recurrence]: ...

    @property
    def transactions(self) -> TransactionRepository: ...

    @property
    def items(self) -> ItemRepository: ...

    @property
    def attachments(self) -> AttachmentRepository: ...

    @property
    def fx_rates(self) -> FxRateRepository: ...

    @property
    def prices(self) -> PriceRepository: ...


class UnitOfWork(Protocol):
    """Transaction boundary. Commits on clean exit, rolls back on any exception.

    Units of work are re-entrant: a service called inside another service's unit of
    work joins the outer one, and only the outermost block commits.
    """

    def __enter__(self) -> Repositories: ...

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


UnitOfWorkFactory = Callable[[], UnitOfWork]
