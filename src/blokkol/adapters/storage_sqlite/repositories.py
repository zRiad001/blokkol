"""SQL implementations of the repository ports.

All SQL in the project lives here. Values are always bound as parameters. The few
f-strings below interpolate only table/column *names* that are module constants,
never user-supplied values. Repositories hold no business rules.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import date
from decimal import Decimal
from typing import Generic, TypeVar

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
from blokkol.core.domain.timeutil import local_date

T = TypeVar("T")

_CHUNK = 500  # stay well under SQLite's bound-variable limit on old builds


def _like(text: str) -> str:
    """Escape LIKE wildcards in user text and wrap it for a contains-match."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _chunks(values: Sequence[str], size: int = _CHUNK) -> list[Sequence[str]]:
    return [values[i : i + size] for i in range(0, len(values), size)]


# --------------------------------------------------------------- generic entity


class _EntityRepo(Generic[T]):
    """Add/get/update/soft-delete/list for the simple id-keyed tables."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        table: str,
        columns: tuple[str, ...],
        to_params: Callable[[T], tuple[object, ...]],
        from_row: Callable[[sqlite3.Row], T],
        *,
        text_column: str | None = "name",
        order_by: str = "casefold(name), id",
    ) -> None:
        self._conn = conn
        self._to_params = to_params
        self._from_row = from_row
        self._table = table
        self._text_column = text_column
        self._order_by = order_by
        cols = ", ".join(columns)
        updatable = [i for i, c in enumerate(columns) if c not in ("id", "created_at")]
        self._updatable = updatable
        self._select = f"SELECT {cols} FROM {table}"
        self._insert = f"INSERT INTO {table} ({cols}) VALUES ({', '.join('?' * len(columns))})"
        assignments = ", ".join(f"{columns[i]} = ?" for i in updatable)
        self._update = f"UPDATE {table} SET {assignments} WHERE id = ?"
        self._soft_delete = (
            f"UPDATE {table} SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL"
        )

    def add(self, entity: T) -> None:
        self._conn.execute(self._insert, self._to_params(entity))

    def get(self, entity_id: str, include_deleted: bool = False) -> T | None:
        sql = f"{self._select} WHERE id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        row = self._conn.execute(sql, (entity_id,)).fetchone()
        return None if row is None else self._from_row(row)

    def update(self, entity: T) -> None:
        params = self._to_params(entity)
        values = [params[i] for i in self._updatable]
        self._conn.execute(self._update, (*values, params[0]))

    def soft_delete(self, entity_id: str, deleted_at: str) -> None:
        self._conn.execute(self._soft_delete, (deleted_at, deleted_at, entity_id))

    def list(
        self, *, text: str | None = None, include_deleted: bool = False, limit: int | None = None
    ) -> list[T]:
        clauses: list[str] = []
        params: list[object] = []
        if not include_deleted:
            clauses.append("deleted_at IS NULL")
        if text and self._text_column:
            clauses.append(f"casefold({self._text_column}) LIKE ? ESCAPE '\\'")
            params.append(_like(text.casefold()))
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"{self._select}{where} ORDER BY {self._order_by} LIMIT ?"
        params.append(-1 if limit is None else limit)
        return [self._from_row(row) for row in self._conn.execute(sql, params)]

    def find_by_name(self, name: str) -> T | None:
        sql = f"{self._select} WHERE casefold(name) = ? AND deleted_at IS NULL LIMIT 1"
        row = self._conn.execute(sql, (name.casefold(),)).fetchone()
        return None if row is None else self._from_row(row)


_STAMPS = ("created_at", "updated_at", "deleted_at")


def _account_repo(conn: sqlite3.Connection) -> _EntityRepo[Account]:
    return _EntityRepo(
        conn,
        "account",
        ("id", "name", "kind", "currency", *_STAMPS),
        lambda a: (a.id, a.name, a.kind, a.currency, a.created_at, a.updated_at, a.deleted_at),
        lambda r: Account(
            r["id"], r["name"], r["kind"], r["currency"], r["created_at"], r["updated_at"],
            r["deleted_at"],
        ),
    )  # fmt: skip


def _vendor_repo(conn: sqlite3.Connection) -> _EntityRepo[Vendor]:
    return _EntityRepo(
        conn,
        "vendor",
        ("id", "name", "kind", *_STAMPS),
        lambda v: (v.id, v.name, v.kind, v.created_at, v.updated_at, v.deleted_at),
        lambda r: Vendor(
            r["id"], r["name"], r["kind"], r["created_at"], r["updated_at"], r["deleted_at"]
        ),
    )


class _CategoryRepo(_EntityRepo[Category]):
    def find_child(self, name: str, parent_id: str | None) -> Category | None:
        sql = (
            f"{self._select} WHERE casefold(name) = ? AND deleted_at IS NULL "
            "AND parent_id IS ? LIMIT 1"
        )
        row = self._conn.execute(sql, (name.casefold(), parent_id)).fetchone()
        return None if row is None else self._from_row(row)


def _category_repo(conn: sqlite3.Connection) -> _CategoryRepo:
    return _CategoryRepo(
        conn,
        "category",
        ("id", "name", "parent_id", *_STAMPS),
        lambda c: (c.id, c.name, c.parent_id, c.created_at, c.updated_at, c.deleted_at),
        lambda r: Category(
            r["id"], r["name"], r["parent_id"], r["created_at"], r["updated_at"], r["deleted_at"]
        ),
    )


def _group_repo(conn: sqlite3.Connection) -> _EntityRepo[Group]:
    return _EntityRepo(
        conn,
        "txn_group",
        ("id", "name", "kind", *_STAMPS),
        lambda g: (g.id, g.name, g.kind, g.created_at, g.updated_at, g.deleted_at),
        lambda r: Group(
            r["id"], r["name"], r["kind"], r["created_at"], r["updated_at"], r["deleted_at"]
        ),
    )


def _tag_repo(conn: sqlite3.Connection) -> _EntityRepo[Tag]:
    return _EntityRepo(
        conn,
        "tag",
        ("id", "name", *_STAMPS),
        lambda t: (t.id, t.name, t.created_at, t.updated_at, t.deleted_at),
        lambda r: Tag(r["id"], r["name"], r["created_at"], r["updated_at"], r["deleted_at"]),
    )


def _product_repo(conn: sqlite3.Connection) -> _EntityRepo[Product]:
    return _EntityRepo(
        conn,
        "product",
        ("id", "name", "brand", "default_category_id", "base_unit", *_STAMPS),
        lambda p: (
            p.id, p.name, p.brand, p.default_category_id, p.base_unit,
            p.created_at, p.updated_at, p.deleted_at,
        ),
        lambda r: Product(
            r["id"], r["name"], r["brand"], r["default_category_id"], r["base_unit"],
            r["created_at"], r["updated_at"], r["deleted_at"],
        ),
    )  # fmt: skip


def _recurrence_repo(conn: sqlite3.Connection) -> _EntityRepo[Recurrence]:
    return _EntityRepo(
        conn,
        "recurrence",
        (
            "id", "rrule", "starts_on", "ends_on", "expected_amount_minor", "currency", "label",
            *_STAMPS,
        ),
        lambda x: (
            x.id, x.rrule, x.starts_on.isoformat(),
            None if x.ends_on is None else x.ends_on.isoformat(),
            x.expected_amount_minor, x.currency, x.label, x.created_at, x.updated_at, x.deleted_at,
        ),
        lambda r: Recurrence(
            r["id"], r["rrule"], date.fromisoformat(r["starts_on"]),
            None if r["ends_on"] is None else date.fromisoformat(r["ends_on"]),
            r["expected_amount_minor"], r["currency"], r["label"],
            r["created_at"], r["updated_at"], r["deleted_at"],
        ),
        text_column="label",
        order_by="created_at, id",
    )  # fmt: skip


# --------------------------------------------------------------- reference data


class CurrencyRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, currency: Currency) -> None:
        self._conn.execute(
            "INSERT INTO currency (code, exponent) VALUES (?, ?)",
            (currency.code, currency.exponent),
        )

    def get(self, code: str) -> Currency | None:
        row = self._conn.execute(
            "SELECT code, exponent FROM currency WHERE code = ?", (code,)
        ).fetchone()
        return None if row is None else Currency(row["code"], row["exponent"])

    def list(self) -> list[Currency]:
        rows = self._conn.execute("SELECT code, exponent FROM currency ORDER BY code")
        return [Currency(r["code"], r["exponent"]) for r in rows]


class UnitRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _make(row: sqlite3.Row) -> Unit:
        return Unit(row["code"], row["base_unit"], Decimal(str(row["factor"])))

    def add(self, unit: Unit) -> None:
        self._conn.execute(
            "INSERT INTO unit (code, base_unit, factor) VALUES (?, ?, ?)",
            (unit.code, unit.base_unit, float(unit.factor)),
        )

    def get(self, code: str) -> Unit | None:
        row = self._conn.execute(
            "SELECT code, base_unit, factor FROM unit WHERE code = ?", (code,)
        ).fetchone()
        return None if row is None else self._make(row)

    def list(self) -> list[Unit]:
        rows = self._conn.execute("SELECT code, base_unit, factor FROM unit ORDER BY code")
        return [self._make(r) for r in rows]


# ------------------------------------------------------------------- tag links


def _load_tags(
    conn: sqlite3.Connection, link_table: str, owner_column: str, owner_ids: Sequence[str]
) -> dict[str, tuple[str, ...]]:
    found: dict[str, list[str]] = defaultdict(list)
    for chunk in _chunks(owner_ids):
        sql = (
            f"SELECT {owner_column} AS owner, tag_id FROM {link_table} "
            f"WHERE {owner_column} IN ({', '.join('?' * len(chunk))}) ORDER BY tag_id"
        )
        for row in conn.execute(sql, tuple(chunk)):
            found[row["owner"]].append(row["tag_id"])
    return {owner: tuple(tags) for owner, tags in found.items()}


def _replace_tags(
    conn: sqlite3.Connection,
    link_table: str,
    owner_column: str,
    owner_id: str,
    tag_ids: Sequence[str],
) -> None:
    conn.execute(f"DELETE FROM {link_table} WHERE {owner_column} = ?", (owner_id,))
    conn.executemany(
        f"INSERT OR IGNORE INTO {link_table} ({owner_column}, tag_id) VALUES (?, ?)",
        [(owner_id, tag_id) for tag_id in tag_ids],
    )


# ---------------------------------------------------------------- transactions

_TXN_COLUMNS = (
    "id", "account_id", "direction", "status", "occurred_at", "tz_offset_min", "amount_minor",
    "currency", "adjustment_minor", "method", "vendor_id", "category_id", "group_id",
    "recurrence_id", "transfer_account_id", "note", "created_at", "updated_at", "deleted_at",
)  # fmt: skip
_TXN_SELECT = "SELECT " + ", ".join(f"t.{c}" for c in _TXN_COLUMNS) + ' FROM "transaction" t'
_TXN_UPDATE_COLUMNS = tuple(c for c in _TXN_COLUMNS if c not in ("id", "created_at"))
_LOCAL_DATE = "date(t.occurred_at, printf('%+d minutes', t.tz_offset_min))"
_SUBTREE_CTE = (
    "WITH RECURSIVE sub(id) AS ("
    "SELECT ? UNION ALL SELECT c.id FROM category c JOIN sub ON c.parent_id = sub.id) "
)


def _txn_from_row(row: sqlite3.Row, tags: tuple[str, ...] = ()) -> Transaction:
    return Transaction(**{c: row[c] for c in _TXN_COLUMNS}, tag_ids=tags)


class TransactionRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, txn: Transaction) -> None:
        cols = ", ".join(_TXN_COLUMNS)
        marks = ", ".join("?" * len(_TXN_COLUMNS))
        self._conn.execute(
            f'INSERT INTO "transaction" ({cols}) VALUES ({marks})',
            tuple(getattr(txn, c) for c in _TXN_COLUMNS),
        )

    def get(self, txn_id: str, include_deleted: bool = False) -> Transaction | None:
        sql = f"{_TXN_SELECT} WHERE t.id = ?"
        if not include_deleted:
            sql += " AND t.deleted_at IS NULL"
        row = self._conn.execute(sql, (txn_id,)).fetchone()
        if row is None:
            return None
        tags = _load_tags(self._conn, "transaction_tag", "transaction_id", [txn_id])
        return _txn_from_row(row, tags.get(txn_id, ()))

    def update(self, txn: Transaction) -> None:
        assignments = ", ".join(f"{c} = ?" for c in _TXN_UPDATE_COLUMNS)
        values = [getattr(txn, c) for c in _TXN_UPDATE_COLUMNS]
        self._conn.execute(
            f'UPDATE "transaction" SET {assignments} WHERE id = ?', (*values, txn.id)
        )

    def soft_delete(self, txn_id: str, deleted_at: str) -> None:
        self._conn.execute(
            'UPDATE "transaction" SET deleted_at = ?, updated_at = ? '
            "WHERE id = ? AND deleted_at IS NULL",
            (deleted_at, deleted_at, txn_id),
        )

    def set_tags(self, txn_id: str, tag_ids: Sequence[str]) -> None:
        _replace_tags(self._conn, "transaction_tag", "transaction_id", txn_id, tag_ids)

    def search(
        self, filters: TxnFilter, limit: int | None = 100, offset: int = 0
    ) -> list[Transaction]:
        prefix, where, params = self._build_where(filters)
        sql = (
            f"{prefix}{_TXN_SELECT} WHERE {' AND '.join(where)} "
            "ORDER BY t.occurred_at DESC, t.id DESC LIMIT ? OFFSET ?"
        )
        rows = self._conn.execute(sql, (*params, -1 if limit is None else limit, offset)).fetchall()
        tags = _load_tags(self._conn, "transaction_tag", "transaction_id", [r["id"] for r in rows])
        return [_txn_from_row(r, tags.get(r["id"], ())) for r in rows]

    @staticmethod
    def _build_where(f: TxnFilter) -> tuple[str, list[str], list[object]]:
        where = ["t.deleted_at IS NULL"]
        params: list[object] = []
        prefix = ""
        if f.date_from is not None:
            where.append(f"{_LOCAL_DATE} >= ?")
            params.append(f.date_from.isoformat())
        if f.date_to is not None:
            where.append(f"{_LOCAL_DATE} <= ?")
            params.append(f.date_to.isoformat())
        for column, value in (
            ("direction", f.direction),
            ("account_id", f.account_id),
            ("vendor_id", f.vendor_id),
            ("group_id", f.group_id),
            ("status", f.status),
        ):
            if value is not None:
                where.append(f"t.{column} = ?")
                params.append(value)
        if f.category_id is not None:
            prefix = _SUBTREE_CTE
            where.append(
                "(t.category_id IN (SELECT id FROM sub) OR EXISTS (SELECT 1 FROM item i "
                "WHERE i.transaction_id = t.id AND i.deleted_at IS NULL "
                "AND i.category_id IN (SELECT id FROM sub)))"
            )
            params.insert(0, f.category_id)  # the CTE placeholder comes first in the SQL
        if f.tag_id is not None:
            where.append(
                "EXISTS (SELECT 1 FROM transaction_tag tt "
                "WHERE tt.transaction_id = t.id AND tt.tag_id = ?)"
            )
            params.append(f.tag_id)
        if f.min_amount_minor is not None:
            where.append("t.amount_minor >= ?")
            params.append(f.min_amount_minor)
        if f.max_amount_minor is not None:
            where.append("t.amount_minor <= ?")
            params.append(f.max_amount_minor)
        if f.text:
            like = _like(f.text.casefold())
            where.append(
                "(casefold(t.note) LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM item i "
                "WHERE i.transaction_id = t.id AND i.deleted_at IS NULL "
                "AND casefold(i.name) LIKE ? ESCAPE '\\'))"
            )
            params.extend([like, like])
        return prefix, where, params

    def recurrence_dates(self, recurrence_id: str) -> set[date]:
        rows = self._conn.execute(
            'SELECT occurred_at, tz_offset_min FROM "transaction" WHERE recurrence_id = ?',
            (recurrence_id,),
        )
        return {local_date(r["occurred_at"], r["tz_offset_min"]) for r in rows}

    def first_for_recurrence(self, recurrence_id: str) -> Transaction | None:
        row = self._conn.execute(
            f"{_TXN_SELECT} WHERE t.recurrence_id = ? ORDER BY t.id LIMIT 1", (recurrence_id,)
        ).fetchone()
        return None if row is None else _txn_from_row(row)


# ------------------------------------------------------------------------ items

_ITEM_COLUMNS = (
    "id", "transaction_id", "position", "name", "product_id", "category_id", "item_type",
    "quantity_milli", "unit", "list_price_minor", "discount_minor", "line_total_minor", "note",
    "created_at", "updated_at", "deleted_at",
)  # fmt: skip
_ITEM_SELECT = f"SELECT {', '.join(_ITEM_COLUMNS)} FROM item"
_ITEM_UPDATE_COLUMNS = tuple(c for c in _ITEM_COLUMNS if c not in ("id", "created_at"))


def _item_from_row(row: sqlite3.Row, tags: tuple[str, ...] = ()) -> Item:
    return Item(**{c: row[c] for c in _ITEM_COLUMNS}, tag_ids=tags)


class ItemRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, item: Item) -> None:
        cols = ", ".join(_ITEM_COLUMNS)
        marks = ", ".join("?" * len(_ITEM_COLUMNS))
        self._conn.execute(
            f"INSERT INTO item ({cols}) VALUES ({marks})",
            tuple(getattr(item, c) for c in _ITEM_COLUMNS),
        )

    def get(self, item_id: str, include_deleted: bool = False) -> Item | None:
        sql = f"{_ITEM_SELECT} WHERE id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        row = self._conn.execute(sql, (item_id,)).fetchone()
        if row is None:
            return None
        tags = _load_tags(self._conn, "item_tag", "item_id", [item_id])
        return _item_from_row(row, tags.get(item_id, ()))

    def update(self, item: Item) -> None:
        assignments = ", ".join(f"{c} = ?" for c in _ITEM_UPDATE_COLUMNS)
        values = [getattr(item, c) for c in _ITEM_UPDATE_COLUMNS]
        self._conn.execute(f"UPDATE item SET {assignments} WHERE id = ?", (*values, item.id))

    def soft_delete(self, item_id: str, deleted_at: str) -> None:
        self._conn.execute(
            "UPDATE item SET deleted_at = ?, updated_at = ? WHERE id = ? AND deleted_at IS NULL",
            (deleted_at, deleted_at, item_id),
        )

    def soft_delete_for_transaction(self, txn_id: str, deleted_at: str) -> None:
        self._conn.execute(
            "UPDATE item SET deleted_at = ?, updated_at = ? "
            "WHERE transaction_id = ? AND deleted_at IS NULL",
            (deleted_at, deleted_at, txn_id),
        )

    def for_transaction(self, txn_id: str) -> list[Item]:
        return self.for_transactions([txn_id]).get(txn_id, [])

    def for_transactions(self, txn_ids: Sequence[str]) -> dict[str, list[Item]]:
        result: dict[str, list[Item]] = defaultdict(list)
        rows: list[sqlite3.Row] = []
        for chunk in _chunks(txn_ids):
            sql = (
                f"{_ITEM_SELECT} WHERE deleted_at IS NULL "
                f"AND transaction_id IN ({', '.join('?' * len(chunk))}) ORDER BY position, id"
            )
            rows.extend(self._conn.execute(sql, tuple(chunk)))
        tags = _load_tags(self._conn, "item_tag", "item_id", [r["id"] for r in rows])
        for row in rows:
            result[row["transaction_id"]].append(_item_from_row(row, tags.get(row["id"], ())))
        return dict(result)

    def set_tags(self, item_id: str, tag_ids: Sequence[str]) -> None:
        _replace_tags(self._conn, "item_tag", "item_id", item_id, tag_ids)

    def next_position(self, txn_id: str) -> int:
        row = self._conn.execute(
            "SELECT COALESCE(MAX(position) + 1, 0) FROM item "
            "WHERE transaction_id = ? AND deleted_at IS NULL",
            (txn_id,),
        ).fetchone()
        return int(row[0])


# ------------------------------------------------------------- misc and prices


class AttachmentRepo:
    _COLUMNS = "id, transaction_id, rel_path, kind, created_at, deleted_at"

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    @staticmethod
    def _make(row: sqlite3.Row) -> Attachment:
        return Attachment(
            row["id"], row["transaction_id"], row["rel_path"], row["kind"],
            row["created_at"], row["deleted_at"],
        )  # fmt: skip

    def add(self, attachment: Attachment) -> None:
        self._conn.execute(
            f"INSERT INTO attachment ({self._COLUMNS}) VALUES (?, ?, ?, ?, ?, ?)",
            (
                attachment.id, attachment.transaction_id, attachment.rel_path, attachment.kind,
                attachment.created_at, attachment.deleted_at,
            ),
        )  # fmt: skip

    def get(self, attachment_id: str, include_deleted: bool = False) -> Attachment | None:
        sql = f"SELECT {self._COLUMNS} FROM attachment WHERE id = ?"
        if not include_deleted:
            sql += " AND deleted_at IS NULL"
        row = self._conn.execute(sql, (attachment_id,)).fetchone()
        return None if row is None else self._make(row)

    def for_transaction(self, txn_id: str) -> list[Attachment]:
        rows = self._conn.execute(
            f"SELECT {self._COLUMNS} FROM attachment "
            "WHERE transaction_id = ? AND deleted_at IS NULL ORDER BY id",
            (txn_id,),
        )
        return [self._make(r) for r in rows]

    def soft_delete(self, attachment_id: str, deleted_at: str) -> None:
        self._conn.execute(
            "UPDATE attachment SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
            (deleted_at, attachment_id),
        )


class FxRateRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def set(self, rate: FxRate) -> None:
        self._conn.execute(
            "INSERT INTO fx_rate (on_date, from_ccy, to_ccy, rate) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (on_date, from_ccy, to_ccy) DO UPDATE SET rate = excluded.rate",
            (rate.on_date.isoformat(), rate.from_ccy, rate.to_ccy, rate.rate),
        )

    def get(self, on_date: date, from_ccy: str, to_ccy: str) -> FxRate | None:
        row = self._conn.execute(
            "SELECT on_date, from_ccy, to_ccy, rate FROM fx_rate "
            "WHERE on_date = ? AND from_ccy = ? AND to_ccy = ?",
            (on_date.isoformat(), from_ccy, to_ccy),
        ).fetchone()
        if row is None:
            return None
        return FxRate(
            date.fromisoformat(row["on_date"]), row["from_ccy"], row["to_ccy"], row["rate"]
        )


class PriceRepo:
    """Reads the derived ``v_item_unit_price`` view (floats are fine here)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def price_points(self, product_id: str, since: date | None = None) -> list[PricePoint]:
        sql = (
            "SELECT v.item_id, v.transaction_id, v.occurred_at, v.vendor_id, "
            "ven.name AS vendor_name, v.currency, v.base_unit, v.paid_minor_per_base_unit, "
            "v.list_minor_per_base_unit, v.line_total_minor, v.base_quantity "
            "FROM v_item_unit_price v LEFT JOIN vendor ven ON ven.id = v.vendor_id "
            "WHERE v.product_id = ?"
        )
        params: list[object] = [product_id]
        if since is not None:
            sql += " AND v.occurred_at >= ?"
            params.append(f"{since.isoformat()}T00:00:00Z")
        sql += " ORDER BY v.occurred_at, v.item_id"
        return [
            PricePoint(
                item_id=r["item_id"],
                transaction_id=r["transaction_id"],
                occurred_at=r["occurred_at"],
                vendor_id=r["vendor_id"],
                vendor_name=r["vendor_name"],
                currency=r["currency"],
                base_unit=r["base_unit"],
                paid_minor_per_base_unit=r["paid_minor_per_base_unit"],
                list_minor_per_base_unit=r["list_minor_per_base_unit"],
                line_total_minor=r["line_total_minor"],
                base_quantity=r["base_quantity"],
            )
            for r in self._conn.execute(sql, params)
        ]


class SqliteRepositories:
    """All repositories bound to one connection."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.currencies = CurrencyRepo(conn)
        self.units = UnitRepo(conn)
        self.accounts = _account_repo(conn)
        self.vendors = _vendor_repo(conn)
        self.categories = _category_repo(conn)
        self.groups = _group_repo(conn)
        self.tags = _tag_repo(conn)
        self.products = _product_repo(conn)
        self.recurrences = _recurrence_repo(conn)
        self.transactions = TransactionRepo(conn)
        self.items = ItemRepo(conn)
        self.attachments = AttachmentRepo(conn)
        self.fx_rates = FxRateRepo(conn)
        self.prices = PriceRepo(conn)
