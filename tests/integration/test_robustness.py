"""Robustness: Unicode, concurrent writers, randomized invariants, volume, DB integrity."""

from __future__ import annotations

import random
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from blokkol.bootstrap import Services, open_services
from blokkol.core.domain.errors import BlokkolError
from blokkol.core.domain.models import (
    ItemDraft,
    ItemPatch,
    NewItem,
    NewTransaction,
    Period,
    TransactionPatch,
    TxnFilter,
)
from factories import item, make_account, make_txn


def assert_database_healthy(svc: Services) -> None:
    conn = svc._database.connection
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    # Every live item belongs to a live transaction and satisfies the money identity.
    orphans = conn.execute(
        'SELECT COUNT(*) FROM item i JOIN "transaction" t ON t.id = i.transaction_id '
        "WHERE i.deleted_at IS NULL AND t.deleted_at IS NOT NULL"
    ).fetchone()[0]
    assert orphans == 0
    over = conn.execute(
        'SELECT t.id FROM "transaction" t JOIN item i ON i.transaction_id = t.id '
        "WHERE t.deleted_at IS NULL AND i.deleted_at IS NULL "
        "GROUP BY t.id HAVING SUM(i.line_total_minor) + t.adjustment_minor > t.amount_minor"
    ).fetchall()
    assert over == []


def test_unicode_survives_storage_search_and_reports(svc: Services) -> None:
    acc = make_account(svc, "Əsas hesab")
    vendor = svc.catalog.upsert_vendor("Çörək evi 🥖")
    cat = svc.catalog.upsert_category("Ərzaq")
    txn = make_txn(
        svc,
        acc,
        500,
        vendor_id=vendor.id,
        category_id=cat.id,
        note="Şirniyyat və süd — “təzə”",
        items=[item("Süd 1L ığıüöçş", 500)],
    )
    loaded = svc.transactions.get(txn.id)
    assert loaded.transaction.note == "Şirniyyat və süd — “təzə”"
    assert loaded.items[0].name == "Süd 1L ığıüöçş"
    assert (
        svc.catalog.find_account("əsas hesab").name == "Əsas hesab"
    )  # case-insensitive for ASCII only
    assert [t.id for t in svc.transactions.search(TxnFilter(text="süd"))] == [txn.id]
    rows = svc.reports.summary(
        Period(datetime.now(UTC).date().replace(day=1), datetime.now(UTC).date()), "vendor"
    )
    assert rows is not None
    assert_database_healthy(svc)


def test_sql_metacharacters_are_data_not_code(svc: Services) -> None:
    acc = make_account(svc)
    nasty = 'x\'); DROP TABLE "transaction"; --'
    vendor = svc.catalog.upsert_vendor(nasty)
    txn = make_txn(svc, acc, 100, vendor_id=vendor.id, note=nasty, items=[item(nasty, 100)])
    assert svc.transactions.get(txn.id).transaction.note == nasty
    assert svc.transactions.search(TxnFilter(text="'); DROP")) != []
    assert (
        svc.transactions.search(TxnFilter(text="%")) == []
    )  # a literal percent sign, not a wildcard
    assert_database_healthy(svc)


def test_two_connections_write_the_same_file_concurrently(db_path: Path) -> None:
    errors: list[BaseException] = []
    first = open_services(db_path)
    first.catalog.add_account("Main", "bank", "EUR")
    first.close()

    def worker(tag: int) -> None:
        try:
            with open_services(db_path) as svc:
                acc = svc.catalog.find_account("Main")
                for n in range(40):
                    make_txn(svc, acc, 100 + n, note=f"w{tag}-{n}", items=[item("i", 100 + n)])
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with open_services(db_path) as svc:
        assert len(svc.transactions.search(limit=None)) == 160
        assert_database_healthy(svc)


def test_reader_is_not_blocked_by_an_open_writer(db_path: Path) -> None:
    with open_services(db_path) as writer, open_services(db_path) as reader:
        acc = writer.catalog.add_account("Main", "bank", "EUR")
        make_txn(writer, acc, 100)
        # WAL: a reader on another connection sees committed data while the writer idles.
        assert len(reader.transactions.search()) == 1


def test_randomized_operations_never_break_the_invariants(svc: Services) -> None:
    rng = random.Random(20261129)
    acc = make_account(svc, "A")
    other = make_account(svc, "B")
    product = svc.catalog.upsert_product("Rice", "kg")
    units = ["g", "kg", None]
    ids: list[str] = []
    rejected = 0

    for step in range(600):
        action = rng.choice(
            ["add", "add_item", "update_item", "remove_item", "update_txn", "save", "delete"]
        )
        try:
            if action == "add" or not ids:
                amount = rng.randint(0, 5000)
                adj = rng.choice([0, 0, -rng.randint(0, 100), rng.randint(0, 100)])
                direction = rng.choice(["in", "out", "transfer"])
                new = NewTransaction(
                    account_id=acc.id,
                    direction=direction,  # type: ignore[arg-type]
                    amount_minor=amount,
                    occurred_at=datetime(2026, 1, 1, tzinfo=UTC) + timedelta(hours=step),
                    adjustment_minor=adj,
                    transfer_account_id=other.id if direction == "transfer" else None,
                )
                n_items = rng.randint(0, 3)
                items = [
                    NewItem(
                        f"it{k}",
                        rng.randint(0, 2000),
                        discount_minor=0,
                        unit=(u := rng.choice(units)),
                        product_id=product.id if u else None,
                        quantity_milli=rng.randint(1, 3000),
                    )
                    for k in range(n_items)
                ]
                ids.append(
                    svc.transactions.add_transaction(
                        new, items, require_exact=rng.random() < 0.5
                    ).id
                )
            else:
                txn_id = rng.choice(ids)
                full = svc.transactions.get(txn_id)
                if action == "add_item":
                    price = rng.randint(0, 3000)
                    svc.transactions.add_item(
                        txn_id, NewItem("x", price, discount_minor=rng.randint(0, price))
                    )
                elif action == "update_item" and full.items:
                    victim = rng.choice(full.items)
                    svc.transactions.update_item(
                        victim.id,
                        ItemPatch(
                            list_price_minor=rng.randint(0, 3000),
                            discount_minor=rng.randint(0, 100),
                        ),
                    )
                elif action == "remove_item" and full.items:
                    svc.transactions.remove_item(rng.choice(full.items).id)
                elif action == "update_txn":
                    svc.transactions.update_transaction(
                        txn_id,
                        TransactionPatch(
                            amount_minor=rng.randint(0, 5000),
                            adjustment_minor=rng.randint(-100, 100),
                        ),
                    )
                elif action == "save":
                    drafts = [
                        ItemDraft(NewItem(i.name, rng.randint(0, 2000)), i.id) for i in full.items
                    ] + [ItemDraft(NewItem("new", rng.randint(0, 500)))]
                    svc.transactions.save_items(txn_id, drafts)
                elif action == "delete" and rng.random() < 0.2:
                    svc.transactions.delete_transaction(txn_id)
                    ids.remove(txn_id)
        except BlokkolError:
            rejected += 1  # refusing a bad write is correct; corrupting data is not

    assert rejected > 0  # the generator really does hit the guards
    assert_database_healthy(svc)
    for txn in svc.transactions.search(limit=None):
        report = svc.transactions.reconcile_report(txn.id)
        assert report.difference_minor >= 0 or report.item_count == 0
        assert (
            report.items_total_minor + report.adjustment_minor + report.difference_minor
            == report.amount_minor
        )


def test_volume_sanity(svc: Services) -> None:
    acc = make_account(svc)
    vendor = svc.catalog.upsert_vendor("Lidl")
    base = datetime(2025, 1, 1, tzinfo=UTC)
    started = time.perf_counter()
    for n in range(3000):
        svc.transactions.add_transaction(
            NewTransaction(acc.id, "out", 300, base + timedelta(hours=n), vendor_id=vendor.id),
            [NewItem("a", 100), NewItem("b", 200)],
        )
    insert_s = time.perf_counter() - started
    started = time.perf_counter()
    report = svc.reports.summary(
        Period(base.date(), (base + timedelta(days=200)).date()), "category"
    )
    results = svc.transactions.search(TxnFilter(text="a"), limit=50)
    query_s = time.perf_counter() - started
    assert report.totals[0].transaction_count == 3000
    assert len(results) == 50
    # Generous ceilings: this guards against accidental O(n^2) behaviour, not micro-speed.
    assert insert_s < 60, insert_s
    assert query_s < 10, query_s
    assert_database_healthy(svc)


def test_foreign_keys_are_enforced_on_every_connection(db_path: Path) -> None:
    with open_services(db_path) as svc:
        conn = svc._database.connection
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO account (id, name, kind, currency, created_at, updated_at) "
                "VALUES ('x', 'x', 'bank', 'ZZZ', 't', 't')"
            )
