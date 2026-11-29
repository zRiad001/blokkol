"""M1: schema, migrations, repositories, unit of work."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from blokkol.adapters.storage_sqlite import db as dbmod
from blokkol.adapters.storage_sqlite.db import Database, MigrationError, find_migrations_dir
from blokkol.adapters.storage_sqlite.unit_of_work import SqliteUnitOfWork
from blokkol.core.domain.errors import ConstraintViolation
from blokkol.core.domain.models import (
    Account,
    Attachment,
    Category,
    Currency,
    FxRate,
    Group,
    Item,
    Product,
    Recurrence,
    Tag,
    Transaction,
    TxnFilter,
    Unit,
    Vendor,
)

TS = "2026-10-10T11:35:00Z"


@pytest.fixture
def database(tmp_path: Path) -> Database:
    return Database(tmp_path / "t.db")


def _txn(txn_id: str = "T1", **overrides: object) -> Transaction:
    base: dict[str, object] = {
        "id": txn_id, "account_id": "A1", "direction": "out", "status": "posted",
        "occurred_at": TS, "tz_offset_min": 120, "amount_minor": 2340, "currency": "EUR",
        "adjustment_minor": 0, "method": "card", "vendor_id": "V1", "category_id": "C1",
        "group_id": "G1", "recurrence_id": None, "transfer_account_id": None, "note": "weekly shop",
        "created_at": TS, "updated_at": TS, "deleted_at": None, "tag_ids": ("TG1",),
    }  # fmt: skip
    base.update(overrides)
    return Transaction(**base)  # type: ignore[arg-type]


def _item(item_id: str = "I1", **overrides: object) -> Item:
    base: dict[str, object] = {
        "id": item_id, "transaction_id": "T1", "position": 0, "name": "Milk 1L",
        "product_id": "P1", "category_id": None, "item_type": "food", "quantity_milli": 2000,
        "unit": "l", "list_price_minor": 240, "discount_minor": 40, "line_total_minor": 200,
        "note": None, "created_at": TS, "updated_at": TS, "deleted_at": None, "tag_ids": ("TG1",),
    }  # fmt: skip
    base.update(overrides)
    return Item(**base)  # type: ignore[arg-type]


def _seed_refs(db: Database) -> SqliteUnitOfWork:
    uow = SqliteUnitOfWork(db)
    with uow as r:
        r.accounts.add(Account("A1", "Main", "bank", "EUR", TS, TS))
        r.accounts.add(Account("A2", "Cash", "cash", "EUR", TS, TS))
        r.vendors.add(Vendor("V1", "Lidl", "supermarket", TS, TS))
        r.categories.add(Category("C1", "Groceries", None, TS, TS))
        r.groups.add(Group("G1", "Holiday", "trip", TS, TS))
        r.tags.add(Tag("TG1", "organic", TS, TS))
        r.products.add(Product("P1", "Milk", "Brand", "C1", "l", TS, TS))
    return uow


# --- migrations --------------------------------------------------------------


def test_fresh_database_is_migrated_and_seeded(database: Database) -> None:
    conn = database.connection
    assert dbmod.current_version(conn) == 2
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    codes = {r[0] for r in conn.execute("SELECT code FROM currency")}
    assert {"EUR", "USD", "GBP", "CHF", "JPY"} <= codes
    units = {r[0] for r in conn.execute("SELECT code FROM unit")}
    assert {"g", "kg", "ml", "l", "piece", "pack"} <= units
    assert conn.execute("SELECT exponent FROM currency WHERE code='JPY'").fetchone()[0] == 0


def test_rerunning_migrations_is_a_noop(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    Database(path).close()
    second = Database(path)
    assert dbmod.migrate(second.connection) == []
    assert dbmod.current_version(second.connection) == 2


def test_database_newer_than_app_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "t.db"
    Database(path).close()
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(MigrationError):
        Database(path)


def test_failed_migration_leaves_database_untouched(tmp_path: Path) -> None:
    mig = tmp_path / "mig"
    mig.mkdir()
    (mig / "0001_ok.sql").write_text("CREATE TABLE a (x INTEGER);")
    (mig / "0002_bad.sql").write_text("CREATE TABLE b (x INTEGER); CREATE TABLE a (x INTEGER);")
    conn = dbmod.connect(tmp_path / "x.db")
    with pytest.raises(MigrationError):
        dbmod.migrate(conn, mig)
    assert dbmod.current_version(conn) == 1  # 0001 applied, 0002 rolled back as a unit
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "a" in tables
    assert "b" not in tables


def test_migration_numbering_gap_is_detected(tmp_path: Path) -> None:
    mig = tmp_path / "mig"
    mig.mkdir()
    shutil.copy(find_migrations_dir() / "0001_init.sql", mig / "0001_init.sql")
    (mig / "0003_skip.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError):
        dbmod.list_migrations(mig)


# --- round trip of one of everything ----------------------------------------


def test_insert_one_of_everything_and_read_it_back(database: Database) -> None:
    uow = _seed_refs(database)
    recurrence = Recurrence(
        "R1", "FREQ=MONTHLY;BYMONTHDAY=1", date(2026, 1, 1), date(2026, 12, 31), 65000, "EUR",
        "Rent", TS, TS,
    )  # fmt: skip
    txn = _txn(recurrence_id="R1")
    item = _item()
    with uow as r:
        r.currencies.add(Currency("SEK", 2))
        r.units.add(Unit("dl", "l", Decimal("0.1")))
        r.recurrences.add(recurrence)
        r.transactions.add(txn)
        r.transactions.set_tags("T1", ["TG1"])
        r.items.add(item)
        r.items.set_tags("I1", ["TG1"])
        r.attachments.add(Attachment("AT1", "T1", "receipts/1.jpg", "photo", TS))
        r.fx_rates.set(FxRate(date(2026, 10, 10), "EUR", "USD", 1.08))

    with uow as r:
        assert r.currencies.get("SEK") == Currency("SEK", 2)
        assert r.units.get("dl") == Unit("dl", "l", Decimal("0.1"))
        assert r.accounts.get("A1") == Account("A1", "Main", "bank", "EUR", TS, TS)
        assert r.vendors.get("V1") == Vendor("V1", "Lidl", "supermarket", TS, TS)
        assert r.categories.get("C1") == Category("C1", "Groceries", None, TS, TS)
        assert r.groups.get("G1") == Group("G1", "Holiday", "trip", TS, TS)
        assert r.tags.get("TG1") == Tag("TG1", "organic", TS, TS)
        assert r.products.get("P1") == Product("P1", "Milk", "Brand", "C1", "l", TS, TS)
        assert r.recurrences.get("R1") == recurrence
        assert r.transactions.get("T1") == txn
        assert r.items.get("I1") == item
        assert r.items.for_transaction("T1") == [item]
        assert r.attachments.for_transaction("T1") == [
            Attachment("AT1", "T1", "receipts/1.jpg", "photo", TS)
        ]
        assert r.fx_rates.get(date(2026, 10, 10), "EUR", "USD") == FxRate(
            date(2026, 10, 10), "EUR", "USD", 1.08
        )
        assert r.transactions.search(TxnFilter()) == [txn]


def test_update_and_soft_delete_hide_rows(database: Database) -> None:
    uow = _seed_refs(database)
    with uow as r:
        r.vendors.update(Vendor("V1", "Lidl Plus", "supermarket", TS, "2026-11-01T00:00:00Z"))
        r.vendors.soft_delete("V1", "2026-11-02T00:00:00Z")
    with uow as r:
        assert r.vendors.get("V1") is None
        assert r.vendors.list() == []
        gone = r.vendors.get("V1", include_deleted=True)
        assert gone is not None
        assert gone.name == "Lidl Plus"
        assert gone.deleted_at == "2026-11-02T00:00:00Z"
        assert gone.created_at == TS  # created_at is never rewritten
        assert r.vendors.find_by_name("lidl plus") is None


def test_find_by_name_is_case_insensitive_and_list_filters_text(database: Database) -> None:
    uow = _seed_refs(database)
    with uow as r:
        assert r.vendors.find_by_name("LIDL") is not None
        assert [v.name for v in r.vendors.list(text="id")] == ["Lidl"]
        assert r.vendors.list(text="100%") == []  # LIKE wildcards are escaped
        child = Category("C2", "Fruit", "C1", TS, TS)
        r.categories.add(child)
        assert r.categories.find_child("fruit", "C1") == child
        assert r.categories.find_child("fruit", None) is None


# --- constraints proven against the raw connection ---------------------------


def _insert_txn_sql(**overrides: object) -> tuple[str, list[object]]:
    cols: dict[str, object] = {
        "id": "X", "account_id": "A1", "direction": "out", "status": "posted", "occurred_at": TS,
        "tz_offset_min": 0, "amount_minor": 100, "currency": "EUR", "transfer_account_id": None,
        "created_at": TS, "updated_at": TS,
    }  # fmt: skip
    cols.update(overrides)
    names = ", ".join(cols)
    marks = ", ".join("?" * len(cols))
    return f'INSERT INTO "transaction" ({names}) VALUES ({marks})', list(cols.values())


@pytest.fixture
def raw(database: Database) -> sqlite3.Connection:
    _seed_refs(database)
    return database.connection


@pytest.mark.parametrize(
    "overrides",
    [
        {"direction": "sideways"},
        {"status": "maybe"},
        {"amount_minor": -1},
        {"direction": "transfer"},  # transfer without a destination
        {"direction": "out", "transfer_account_id": "A2"},  # destination without transfer
        {"currency": "XXX"},  # unknown currency (foreign key)
        {"account_id": "NOPE"},  # unknown account (foreign key)
    ],
)
def test_transaction_check_constraints(
    raw: sqlite3.Connection, overrides: dict[str, object]
) -> None:
    sql, params = _insert_txn_sql(**overrides)
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(sql, params)


def test_valid_transfer_is_accepted(raw: sqlite3.Connection) -> None:
    sql, params = _insert_txn_sql(direction="transfer", transfer_account_id="A2")
    raw.execute(sql, params)


def _insert_item(raw: sqlite3.Connection, **overrides: object) -> None:
    sql, params = _insert_txn_sql()
    raw.execute(sql, params)
    cols: dict[str, object] = {
        "id": "IX", "transaction_id": "X", "name": "n", "quantity_milli": 1000,
        "list_price_minor": 100, "discount_minor": 0, "line_total_minor": 100,
        "created_at": TS, "updated_at": TS,
    }  # fmt: skip
    cols.update(overrides)
    raw.execute(
        f"INSERT INTO item ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
        list(cols.values()),
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"quantity_milli": 0},
        {"quantity_milli": -5},
        {"discount_minor": -1, "line_total_minor": 101},
        {"line_total_minor": 99},  # must equal list - discount
        {"unit": "furlong"},  # unknown unit (foreign key)
        {"product_id": "NOPE"},
    ],
)
def test_item_check_constraints(raw: sqlite3.Connection, overrides: dict[str, object]) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        _insert_item(raw, **overrides)


def test_valid_item_is_accepted(raw: sqlite3.Connection) -> None:
    _insert_item(raw, list_price_minor=240, discount_minor=40, line_total_minor=200)


def test_other_table_constraints(raw: sqlite3.Connection) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            "INSERT INTO account (id, name, kind, currency, created_at, updated_at) "
            "VALUES ('Z', 'x', 'piggybank', 'EUR', ?, ?)",
            (TS, TS),
        )
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO unit (code, base_unit, factor) VALUES ('zero', 'kg', 0)")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO currency (code, exponent) VALUES ('BAD', 9)")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            "INSERT INTO tag (id, name, created_at, updated_at) VALUES ('TG9', 'organic', ?, ?)",
            (TS, TS),
        )  # tag names are unique
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute("INSERT INTO fx_rate VALUES ('2026-01-01', 'EUR', 'USD', -1)")


# --- unit of work ------------------------------------------------------------


def test_unit_of_work_rolls_back_on_error(database: Database) -> None:
    uow = _seed_refs(database)
    with pytest.raises(RuntimeError), uow as r:
        r.vendors.add(Vendor("V2", "Aldi", None, TS, TS))
        raise RuntimeError("boom")
    with uow as r:
        assert r.vendors.get("V2") is None


def test_integrity_errors_become_constraint_violations(database: Database) -> None:
    uow = _seed_refs(database)
    with pytest.raises(ConstraintViolation), uow as r:
        r.accounts.add(Account("A1", "Duplicate id", "bank", "EUR", TS, TS))


def test_nested_unit_of_work_uses_savepoints(database: Database) -> None:
    uow = _seed_refs(database)
    with uow as outer:
        outer.vendors.add(Vendor("V2", "Aldi", None, TS, TS))
        with pytest.raises(RuntimeError), uow as inner:
            inner.vendors.add(Vendor("V3", "Spar", None, TS, TS))
            raise RuntimeError("inner fails, outer carries on")
        outer.vendors.add(Vendor("V4", "Edeka", None, TS, TS))
    with uow as r:
        assert r.vendors.get("V2") is not None
        assert r.vendors.get("V3") is None  # inner work rolled back
        assert r.vendors.get("V4") is not None  # outer work committed


def test_search_filters(database: Database) -> None:
    uow = _seed_refs(database)
    other_day = datetime(2026, 10, 12, 8, 0, tzinfo=UTC)
    with uow as r:
        r.categories.add(Category("C2", "Fruit", "C1", TS, TS))
        r.transactions.add(_txn("T1", tag_ids=()))
        r.transactions.add(
            _txn(
                "T2",
                occurred_at=other_day.strftime("%Y-%m-%dT%H:%M:%SZ"),
                direction="in",
                amount_minor=5000,
                vendor_id=None,
                category_id=None,
                group_id=None,
                note="salary_50%",
            )
        )
        r.items.add(_item("I1", category_id="C2", transaction_id="T1"))
        r.transactions.set_tags("T1", ["TG1"])

    def ids(**kw: object) -> list[str]:
        with uow as r:
            return [t.id for t in r.transactions.search(TxnFilter(**kw))]  # type: ignore[arg-type]

    assert ids() == ["T2", "T1"]  # newest first
    assert ids(direction="in") == ["T2"]
    assert ids(date_from=date(2026, 10, 11)) == ["T2"]
    assert ids(date_to=date(2026, 10, 10)) == ["T1"]
    assert ids(min_amount_minor=3000) == ["T2"]
    assert ids(max_amount_minor=3000) == ["T1"]
    assert ids(vendor_id="V1") == ["T1"]
    assert ids(group_id="G1") == ["T1"]
    assert ids(tag_id="TG1") == ["T1"]
    assert ids(category_id="C1") == ["T1"]  # includes the descendant C2 via the item
    assert ids(category_id="C2") == ["T1"]
    assert ids(text="milk") == ["T1"]  # item name
    assert ids(text="weekly") == ["T1"]  # note
    assert ids(text="50%") == ["T2"]  # wildcard characters are literal
    assert ids(text="5_%") == []
    assert ids(status="scheduled") == []
    with uow as r:
        assert len(r.transactions.search(TxnFilter(), limit=1)) == 1
        assert [t.id for t in r.transactions.search(TxnFilter(), limit=1, offset=1)] == ["T1"]
