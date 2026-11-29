"""M2: TransactionService invariants (AGENTS.md section 6, rules 1-6 and 8-10)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import (
    ConstraintViolation,
    NotFoundError,
    ReconciliationError,
    UnitMismatchError,
    ValidationError,
)
from blokkol.core.domain.models import (
    UNSET,
    Account,
    ItemPatch,
    NewTransaction,
    TransactionPatch,
    TxnFilter,
    Unit,
)
from factories import item, make_account, make_txn

# --- items are optional ------------------------------------------------------


def test_transaction_without_items_is_valid(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 2340)
    report = svc.transactions.reconcile_report(txn.id)
    assert report.item_count == 0
    assert report.is_reconciled
    assert svc.transactions.get(txn.id).items == ()


def test_currency_defaults_to_account_currency(svc: Services) -> None:
    acc = make_account(svc, currency="JPY")
    assert make_txn(svc, acc, 1000).currency == "JPY"


def test_timestamps_are_stored_utc_with_offset(svc: Services) -> None:
    acc = make_account(svc)
    plus_two = timezone(timedelta(hours=2))
    txn = make_txn(svc, acc, 100, occurred_at=datetime(2026, 10, 10, 13, 35, tzinfo=plus_two))
    stored = svc.transactions.get(txn.id).transaction
    assert stored.occurred_at == "2026-10-10T11:35:00Z"
    assert stored.tz_offset_min == 120
    assert stored.created_at.endswith("Z")


# --- reconciliation (rule 2, Q-006) -----------------------------------------


def test_add_with_items_must_reconcile_exactly(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 500, items=[item("a", 300), item("b", 200)])
    assert svc.transactions.reconcile_report(txn.id).difference_minor == 0


def test_add_with_items_reconciles_with_adjustment(svc: Services) -> None:
    acc = make_account(svc)
    # items 300 + 200, checkout coupon -100, so 400 actually moved
    txn = make_txn(svc, acc, 400, adjustment_minor=-100, items=[item("a", 300), item("b", 200)])
    report = svc.transactions.reconcile_report(txn.id)
    assert (report.items_total_minor, report.adjustment_minor, report.difference_minor) == (
        500,
        -100,
        0,
    )


@pytest.mark.parametrize("amount", [499, 501])
def test_add_with_unbalanced_items_is_rejected_and_nothing_is_saved(
    svc: Services, amount: int
) -> None:
    acc = make_account(svc)
    with pytest.raises(ReconciliationError) as err:
        make_txn(svc, acc, amount, items=[item("a", 300), item("b", 200)])
    assert err.value.difference_minor == amount - 500
    assert svc.transactions.search() == []  # the whole write rolled back


def test_incremental_add_item_may_underallocate_but_never_overallocate(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    svc.transactions.add_item(txn.id, item("a", 300))
    assert svc.transactions.reconcile_report(txn.id).difference_minor == 700  # transient is fine
    svc.transactions.add_item(txn.id, item("b", 700))
    assert svc.transactions.reconcile_report(txn.id).is_reconciled
    with pytest.raises(ReconciliationError):
        svc.transactions.add_item(txn.id, item("c", 1))
    assert len(svc.transactions.get(txn.id).items) == 2


def test_update_item_cannot_overallocate(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=[item("a", 600), item("b", 400)])
    a = svc.transactions.get(txn.id).items[0]
    with pytest.raises(ReconciliationError):
        svc.transactions.update_item(a.id, ItemPatch(list_price_minor=601))
    shrunk = svc.transactions.update_item(a.id, ItemPatch(list_price_minor=500))
    assert shrunk.line_total_minor == 500
    assert svc.transactions.reconcile_report(txn.id).difference_minor == 100


def test_update_transaction_cannot_drop_amount_below_items(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=[item("a", 600), item("b", 400)])
    with pytest.raises(ReconciliationError):
        svc.transactions.update_transaction(txn.id, TransactionPatch(amount_minor=999))
    with pytest.raises(ReconciliationError):
        svc.transactions.update_transaction(txn.id, TransactionPatch(adjustment_minor=1))
    assert svc.transactions.get(txn.id).transaction.amount_minor == 1000  # unchanged
    raised = svc.transactions.update_transaction(txn.id, TransactionPatch(amount_minor=1200))
    assert raised.amount_minor == 1200  # raising it just under-allocates, which is allowed


def test_add_unallocated_item_closes_the_gap(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=None)
    svc.transactions.add_item(txn.id, item("a", 250))
    filler = svc.transactions.add_unallocated_item(txn.id)
    assert filler.name == "Other / unallocated"
    assert filler.line_total_minor == 750
    assert svc.transactions.reconcile_report(txn.id).is_reconciled
    with pytest.raises(ValidationError):  # nothing left to allocate
        svc.transactions.add_unallocated_item(txn.id)


def test_unallocated_item_on_transaction_without_items_takes_amount_minus_adjustment(
    svc: Services,
) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 900, adjustment_minor=-100)
    assert svc.transactions.add_unallocated_item(txn.id).line_total_minor == 1000


def test_reconcile_report_numbers(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, adjustment_minor=50)
    svc.transactions.add_item(txn.id, item("a", 300))
    report = svc.transactions.reconcile_report(txn.id)
    assert report.difference_minor == 1000 - 50 - 300
    assert report.currency == "EUR"
    assert not report.is_reconciled


# --- discounts (rule 5) -----------------------------------------------------


def test_line_total_is_derived_not_trusted(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    saved = svc.transactions.add_item(txn.id, item("Milk", 240, discount_minor=40))
    assert (saved.list_price_minor, saved.discount_minor, saved.line_total_minor) == (240, 40, 200)
    again = svc.transactions.update_item(saved.id, ItemPatch(discount_minor=90))
    assert again.line_total_minor == 150


def test_discount_larger_than_list_price_is_rejected(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    with pytest.raises(ValidationError):
        svc.transactions.add_item(txn.id, item("x", 100, discount_minor=101))
    saved = svc.transactions.add_item(txn.id, item("x", 100, discount_minor=100))
    assert saved.line_total_minor == 0  # a fully discounted item is fine
    with pytest.raises(ValidationError):
        svc.transactions.update_item(saved.id, ItemPatch(list_price_minor=50))


@pytest.mark.parametrize(
    "bad",
    [
        {"list_price_minor": -1},
        {"discount_minor": -1},
        {"quantity_milli": 0},
        {"name": "   "},
    ],
)
def test_invalid_item_values_are_rejected(svc: Services, bad: dict[str, object]) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    fields: dict[str, object] = {"name": "x", "list_price_minor": 100, **bad}
    with pytest.raises(ValidationError):
        svc.transactions.add_item(txn.id, item(**fields))  # type: ignore[arg-type]


# --- units (rule 6) ----------------------------------------------------------


def test_unknown_unit_is_rejected(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    with pytest.raises(ValidationError):
        svc.transactions.add_item(txn.id, item("x", 100, unit="furlong"))


def test_unit_must_match_product_base_unit(svc: Services) -> None:
    acc = make_account(svc)
    milk = svc.catalog.upsert_product("Milk", "l")
    txn = make_txn(svc, acc, 1000)
    svc.transactions.add_item(
        txn.id, item("Milk", 120, product_id=milk.id, unit="ml", quantity_milli=500_000)
    )
    with pytest.raises(UnitMismatchError):
        svc.transactions.add_item(txn.id, item("Milk", 120, product_id=milk.id, unit="kg"))
    with pytest.raises(UnitMismatchError):
        saved = svc.transactions.get(txn.id).items[0]
        svc.transactions.update_item(saved.id, ItemPatch(unit="g"))


def test_item_with_product_but_no_unit_is_fine(svc: Services) -> None:
    acc = make_account(svc)
    milk = svc.catalog.upsert_product("Milk", "l")
    txn = make_txn(svc, acc, 1000)
    svc.transactions.add_item(txn.id, item("Milk", 120, product_id=milk.id))


# --- transfers (rule 4) ------------------------------------------------------


def test_transfer_needs_a_different_destination(svc: Services) -> None:
    a, b = make_account(svc, "A"), make_account(svc, "B")
    ok = make_txn(svc, a, 5000, direction="transfer", transfer_account_id=b.id)
    assert ok.transfer_account_id == b.id
    with pytest.raises(ValidationError):
        make_txn(svc, a, 5000, direction="transfer")
    with pytest.raises(ValidationError):
        make_txn(svc, a, 5000, direction="transfer", transfer_account_id=a.id)
    with pytest.raises(ValidationError):
        make_txn(svc, a, 5000, direction="out", transfer_account_id=b.id)
    with pytest.raises(NotFoundError):
        make_txn(svc, a, 5000, direction="transfer", transfer_account_id="missing")


def test_update_cannot_turn_a_transfer_into_a_self_transfer(svc: Services) -> None:
    a, b = make_account(svc, "A"), make_account(svc, "B")
    txn = make_txn(svc, a, 5000, direction="transfer", transfer_account_id=b.id)
    with pytest.raises(ValidationError):
        svc.transactions.update_transaction(txn.id, TransactionPatch(transfer_account_id=a.id))
    changed = svc.transactions.update_transaction(
        txn.id, TransactionPatch(direction="out", transfer_account_id=None)
    )
    assert changed.direction == "out"


# --- validation of references ------------------------------------------------


def test_unknown_references_are_not_found(svc: Services) -> None:
    acc = make_account(svc)
    ghost = Account("nope", "Ghost", "bank", "EUR", "", "")
    with pytest.raises(NotFoundError):
        make_txn(svc, ghost)
    with pytest.raises(NotFoundError):
        make_txn(svc, acc, vendor_id="missing")
    with pytest.raises(NotFoundError):
        make_txn(svc, acc, category_id="missing")
    with pytest.raises(NotFoundError):
        make_txn(svc, acc, group_id="missing")
    with pytest.raises(NotFoundError):
        make_txn(svc, acc, tag_ids=("missing",))
    with pytest.raises(ValidationError):
        make_txn(svc, acc, currency="XXX")
    with pytest.raises(ValidationError):
        make_txn(svc, acc, -5)


def test_foreign_key_failure_in_storage_surfaces_as_constraint_violation(svc: Services) -> None:
    # Bypass the service-level checks on purpose to prove the adapter translates errors.
    from blokkol.adapters.storage_sqlite.unit_of_work import SqliteUnitOfWork

    database = svc._database
    with pytest.raises(ConstraintViolation), SqliteUnitOfWork(database) as r:
        r.units.add(Unit("zero", "kg", Decimal(0)))  # violates CHECK (factor > 0)


# --- soft delete (rule 8) ----------------------------------------------------


def test_delete_cascades_to_items_and_hides_everything(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 500, items=[item("a", 300), item("b", 200)])
    item_id = svc.transactions.get(txn.id).items[0].id
    svc.transactions.delete_transaction(txn.id)

    with pytest.raises(NotFoundError):
        svc.transactions.get(txn.id)
    with pytest.raises(NotFoundError):
        svc.transactions.update_item(item_id, ItemPatch(name="x"))
    assert svc.transactions.search() == []
    with pytest.raises(NotFoundError):
        svc.transactions.delete_transaction(txn.id)  # already gone

    # The rows still exist (soft delete), items included.
    conn = svc._database.connection
    assert conn.execute('SELECT deleted_at FROM "transaction"').fetchone()[0] is not None
    assert conn.execute("SELECT COUNT(*) FROM item WHERE deleted_at IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM item").fetchone()[0] == 2


def test_remove_item_soft_deletes_one_item(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 500, items=[item("a", 300), item("b", 200)])
    first = svc.transactions.get(txn.id).items[0]
    svc.transactions.remove_item(first.id)
    remaining = svc.transactions.get(txn.id).items
    assert [i.name for i in remaining] == ["b"]
    assert svc.transactions.reconcile_report(txn.id).difference_minor == 300


# --- patches, ordering, tags -------------------------------------------------


def test_update_transaction_patch_semantics(svc: Services) -> None:
    acc = make_account(svc)
    vendor = svc.catalog.upsert_vendor("Lidl")
    txn = make_txn(svc, acc, 1000, vendor_id=vendor.id, note="first", method="card")
    updated = svc.transactions.update_transaction(
        txn.id, TransactionPatch(note="second", method=None)
    )
    assert updated.note == "second"
    assert updated.method is None  # None clears
    assert updated.vendor_id == vendor.id  # UNSET leaves untouched
    assert updated.updated_at >= txn.updated_at
    assert updated.created_at == txn.created_at
    assert TransactionPatch().note is UNSET


def test_update_occurred_at_keeps_utc_and_offset_in_sync(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 100)
    moved = svc.transactions.update_transaction(
        txn.id,
        TransactionPatch(
            occurred_at=datetime(2026, 11, 1, 9, 0, tzinfo=timezone(timedelta(hours=-5)))
        ),
    )
    assert (moved.occurred_at, moved.tz_offset_min) == ("2026-11-01T14:00:00Z", -300)


def test_item_positions_follow_insertion_order(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000)
    for name in ("first", "second", "third"):
        svc.transactions.add_item(txn.id, item(name, 100))
    items = svc.transactions.get(txn.id).items
    assert [i.name for i in items] == ["first", "second", "third"]
    assert [i.position for i in items] == [0, 1, 2]


def test_tags_on_transactions_and_items(svc: Services) -> None:
    acc = make_account(svc)
    organic = svc.catalog.upsert_tag("organic")
    gift = svc.catalog.upsert_tag("gift")
    txn = make_txn(
        svc, acc, 300, tag_ids=(organic.id, organic.id), items=[item("a", 300, tag_ids=(gift.id,))]
    )
    loaded = svc.transactions.get(txn.id)
    assert loaded.transaction.tag_ids == (organic.id,)  # de-duplicated
    assert loaded.items[0].tag_ids == (gift.id,)
    svc.transactions.update_transaction(txn.id, TransactionPatch(tag_ids=(gift.id, organic.id)))
    assert set(svc.transactions.get(txn.id).transaction.tag_ids) == {organic.id, gift.id}
    found = svc.transactions.search(TxnFilter(tag_id=gift.id))
    assert [t.id for t in found] == [txn.id]


def test_search_through_the_service(svc: Services) -> None:
    acc = make_account(svc)
    groceries = svc.catalog.upsert_category("Groceries")
    fruit = svc.catalog.upsert_category("Fruit", groceries.id)
    t1 = make_txn(svc, acc, 300, items=[item("Apples", 300, category_id=fruit.id)])
    make_txn(svc, acc, 900, occurred_at=datetime(2026, 11, 1, tzinfo=UTC), note="rent share")
    assert [t.id for t in svc.transactions.search(TxnFilter(category_id=groceries.id))] == [t1.id]
    assert [t.id for t in svc.transactions.search(TxnFilter(text="appl"))] == [t1.id]
    assert len(svc.transactions.search(TxnFilter(date_from=date(2026, 11, 1)))) == 1
    assert len(svc.transactions.search(limit=1)) == 1


def test_new_transaction_dataclass_is_frozen() -> None:
    new = NewTransaction("a", "out", 1, datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(AttributeError):
        new.amount_minor = 2  # type: ignore[misc]


# --- the derived price view (acceptance example) -----------------------------


def test_price_view_gives_price_per_kilo(svc: Services) -> None:
    acc = make_account(svc)
    flour = svc.catalog.upsert_product("Flour", "kg")
    txn = make_txn(svc, acc, 300)
    svc.transactions.add_item(
        txn.id, item("Flour", 300, product_id=flour.id, unit="g", quantity_milli=1_500_000)
    )  # 1500 g for 3.00 EUR
    row = svc._database.connection.execute(
        "SELECT base_unit, base_quantity, paid_minor_per_base_unit, currency "
        "FROM v_item_unit_price WHERE product_id = ?",
        (flour.id,),
    ).fetchone()
    assert row["base_unit"] == "kg"
    assert row["base_quantity"] == pytest.approx(1.5)
    assert row["paid_minor_per_base_unit"] == pytest.approx(200.0)  # EUR 2.00 per kg
    assert row["currency"] == "EUR"


def test_price_view_ignores_deleted_rows_and_unitless_items(svc: Services) -> None:
    acc = make_account(svc)
    flour = svc.catalog.upsert_product("Flour", "kg")
    txn = make_txn(svc, acc, 600)
    svc.transactions.add_item(txn.id, item("no unit", 100, product_id=flour.id))
    gone = svc.transactions.add_item(
        txn.id, item("Flour", 200, product_id=flour.id, unit="kg", quantity_milli=1000)
    )
    svc.transactions.remove_item(gone.id)
    count = svc._database.connection.execute("SELECT COUNT(*) FROM v_item_unit_price").fetchone()[0]
    assert count == 0
    svc.transactions.delete_transaction(txn.id)
    assert svc.reports.product_price_history(flour.id) == []
