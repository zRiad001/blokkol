"""Reference data: accounts, vendors, categories, products, groups, tags.

``upsert_*`` look a row up by name (case-insensitive, among non-deleted rows) and
create it when missing, so callers such as the CLI and the CSV importer can say
"vendor Lidl" without caring whether it already exists. Attributes passed as
``None`` never overwrite what is already stored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import (
    ACCOUNT_KINDS,
    Account,
    AccountKind,
    Category,
    Currency,
    Group,
    Product,
    Tag,
    Unit,
    Vendor,
)
from blokkol.core.domain.timeutil import to_utc_string, utc_now
from blokkol.core.ids import new_id
from blokkol.core.ports import UnitOfWorkFactory


def _clean_name(name: str, what: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise ValidationError(f"{what} name must not be empty")
    return cleaned


class CatalogService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        clock: Callable[[], datetime] = utc_now,
        id_factory: Callable[[], str] = new_id,
    ) -> None:
        self._uow = uow_factory
        self._clock = clock
        self._new_id = id_factory

    def _now(self) -> str:
        return to_utc_string(self._clock())

    # ---------------------------------------------------------------- currency

    def list_currencies(self) -> list[Currency]:
        with self._uow() as r:
            return r.currencies.list()

    def get_currency(self, code: str) -> Currency:
        with self._uow() as r:
            currency = r.currencies.get(code.upper())
            if currency is None:
                raise ValidationError(f"unknown currency: {code!r}")
            return currency

    def exponent(self, code: str) -> int:
        """Number of minor-unit digits for a currency (2 for EUR, 0 for JPY)."""
        return self.get_currency(code).exponent

    def list_units(self) -> list[Unit]:
        with self._uow() as r:
            return r.units.list()

    # ---------------------------------------------------------------- accounts

    def add_account(self, name: str, kind: AccountKind, currency: str) -> Account:
        """Create an account; the currency must already exist."""
        name = _clean_name(name, "account")
        if kind not in ACCOUNT_KINDS:
            raise ValidationError(f"invalid account kind: {kind!r}")
        now = self._now()
        with self._uow() as r:
            if r.currencies.get(currency.upper()) is None:
                raise ValidationError(f"unknown currency: {currency!r}")
            if r.accounts.find_by_name(name) is not None:
                raise ValidationError(f"an account named {name!r} already exists")
            account = Account(self._new_id(), name, kind, currency.upper(), now, now)
            r.accounts.add(account)
            return account

    def list_accounts(self, include_deleted: bool = False) -> list[Account]:
        with self._uow() as r:
            return r.accounts.list(include_deleted=include_deleted)

    def find_account(self, name_or_id: str) -> Account:
        """Resolve an account by id or (case-insensitive) name."""
        with self._uow() as r:
            account = r.accounts.get(name_or_id) or r.accounts.find_by_name(name_or_id)
            if account is None:
                raise NotFoundError(f"account not found: {name_or_id!r}")
            return account

    # ------------------------------------------------------------------ lookups

    def find_vendor(self, name: str) -> Vendor:
        """Resolve an existing vendor by name; never creates one."""
        with self._uow() as r:
            vendor = r.vendors.get(name) or r.vendors.find_by_name(name)
            if vendor is None:
                raise NotFoundError(f"vendor not found: {name!r}")
            return vendor

    def find_category(self, name: str) -> Category:
        """Resolve an existing category by id or name (first match if a name repeats)."""
        with self._uow() as r:
            found = r.categories.get(name)
            if found is None:
                wanted = " ".join(name.split()).casefold()
                found = next(
                    (c for c in r.categories.list(text=name) if c.name.casefold() == wanted), None
                )
            if found is None:
                raise NotFoundError(f"category not found: {name!r}")
            return found

    def find_group(self, name: str) -> Group:
        with self._uow() as r:
            group = r.groups.get(name) or r.groups.find_by_name(name)
            if group is None:
                raise NotFoundError(f"group not found: {name!r}")
            return group

    def find_tag(self, name: str) -> Tag:
        with self._uow() as r:
            tag = r.tags.get(name) or r.tags.find_by_name(name)
            if tag is None:
                raise NotFoundError(f"tag not found: {name!r}")
            return tag

    # ----------------------------------------------------------------- vendors

    def upsert_vendor(self, name: str, kind: str | None = None) -> Vendor:
        name = _clean_name(name, "vendor")
        now = self._now()
        with self._uow() as r:
            existing = r.vendors.find_by_name(name)
            if existing is None:
                vendor = Vendor(self._new_id(), name, kind, now, now)
                r.vendors.add(vendor)
                return vendor
            if kind is not None and kind != existing.kind:
                existing = replace(existing, kind=kind, updated_at=now)
                r.vendors.update(existing)
            return existing

    def list_vendors(self, text: str | None = None) -> list[Vendor]:
        with self._uow() as r:
            return r.vendors.list(text=text)

    # -------------------------------------------------------------- categories

    def upsert_category(self, name: str, parent_id: str | None = None) -> Category:
        name = _clean_name(name, "category")
        now = self._now()
        with self._uow() as r:
            if parent_id is not None and r.categories.get(parent_id) is None:
                raise NotFoundError(f"category not found: {parent_id}")
            existing = r.categories.find_child(name, parent_id)
            if existing is not None:
                return existing
            category = Category(self._new_id(), name, parent_id, now, now)
            r.categories.add(category)
            return category

    def list_categories(self, text: str | None = None) -> list[Category]:
        with self._uow() as r:
            return r.categories.list(text=text)

    # ---------------------------------------------------------------- products

    def upsert_product(
        self,
        name: str,
        base_unit: str,
        brand: str | None = None,
        default_category_id: str | None = None,
    ) -> Product:
        """Create or update a product. ``base_unit`` must be a known unit family."""
        name = _clean_name(name, "product")
        now = self._now()
        with self._uow() as r:
            if base_unit not in {u.base_unit for u in r.units.list()}:
                raise ValidationError(f"unknown base unit: {base_unit!r}")
            if default_category_id is not None and r.categories.get(default_category_id) is None:
                raise NotFoundError(f"category not found: {default_category_id}")
            existing = r.products.find_by_name(name)
            if existing is None:
                product = Product(
                    self._new_id(), name, brand, default_category_id, base_unit, now, now
                )
                r.products.add(product)
                return product
            if existing.base_unit != base_unit:
                raise ValidationError(
                    f"product {name!r} already exists with base unit {existing.base_unit!r}"
                )
            updated = replace(
                existing,
                brand=brand if brand is not None else existing.brand,
                default_category_id=(
                    default_category_id
                    if default_category_id is not None
                    else existing.default_category_id
                ),
                updated_at=now,
            )
            if updated != replace(existing, updated_at=now):
                r.products.update(updated)
                return updated
            return existing

    def list_products(self, text: str | None = None) -> list[Product]:
        with self._uow() as r:
            return r.products.list(text=text)

    def find_product(self, name_or_id: str) -> Product:
        with self._uow() as r:
            product = r.products.get(name_or_id) or r.products.find_by_name(name_or_id)
            if product is None:
                raise NotFoundError(f"product not found: {name_or_id!r}")
            return product

    # ------------------------------------------------------------------ groups

    def upsert_group(self, name: str, kind: str | None = None) -> Group:
        name = _clean_name(name, "group")
        now = self._now()
        with self._uow() as r:
            existing = r.groups.find_by_name(name)
            if existing is None:
                group = Group(self._new_id(), name, kind, now, now)
                r.groups.add(group)
                return group
            if kind is not None and kind != existing.kind:
                existing = replace(existing, kind=kind, updated_at=now)
                r.groups.update(existing)
            return existing

    def list_groups(self, text: str | None = None) -> list[Group]:
        with self._uow() as r:
            return r.groups.list(text=text)

    # -------------------------------------------------------------------- tags

    def upsert_tag(self, name: str) -> Tag:
        name = _clean_name(name, "tag")
        now = self._now()
        with self._uow() as r:
            existing = r.tags.find_by_name(name)
            if existing is not None:
                return existing
            tag = Tag(self._new_id(), name, now, now)
            r.tags.add(tag)
            return tag

    def list_tags(self, text: str | None = None) -> list[Tag]:
        with self._uow() as r:
            return r.tags.list(text=text)
