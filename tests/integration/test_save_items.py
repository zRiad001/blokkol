"""``save_items`` (atomic editor save) and the non-strict ``add_transaction`` mode."""

from __future__ import annotations

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import NotFoundError, ReconciliationError, ValidationError
from blokkol.core.domain.models import ItemDraft, NewTransaction, TransactionPatch
from blokkol.core.domain.reconcile import (
    line_total,
    reconcile_difference,
    reconcile_state,
)
from factories import NOON, item, make_account, make_txn


def test_reconcile_helpers() -> None:
    assert line_total(240, 40) == 200
    assert reconcile_difference(1000, -100, [600, 500]) == 0
    assert reconcile_state(1000, 0, []) == "no_items"
    assert reconcile_state(1000, 0, [1000]) == "balanced"
    assert reconcile_state(1000, 0, [400]) == "under"
    assert reconcile_state(1000, 0, [1100]) == "over"
    assert reconcile_state(900, -100, [600, 400]) == "balanced"


def test_non_strict_add_allows_under_but_not_over(svc: Services) -> None:
    acc = make_account(svc)
    new = NewTransaction(acc.id, "out", 1000, NOON)
    partial = svc.transactions.add_transaction(new, [item("a", 400)], require_exact=False)
    assert svc.transactions.reconcile_report(partial.id).difference_minor == 600
    with pytest.raises(ReconciliationError):
        svc.transactions.add_transaction(new, [item("a", 1100)], require_exact=False)
    with pytest.raises(ReconciliationError):  # the default stays strict
        svc.transactions.add_transaction(new, [item("a", 400)])


def test_save_items_adds_updates_removes_and_reorders(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=[item("milk", 300), item("bread", 200), item("tea", 500)])
    milk, bread, tea = svc.transactions.get(txn.id).items

    saved = svc.transactions.save_items(
        txn.id,
        [
            ItemDraft(
                item("tea", 450, discount_minor=50), item_id=tea.id
            ),  # moved first, discounted
            ItemDraft(item("milk", 300), item_id=milk.id),
            ItemDraft(item("jam", 250)),  # new
        ],  # bread is not mentioned: removed
    )
    assert [i.name for i in saved.items] == ["tea", "milk", "jam"]
    again = svc.transactions.get(txn.id)
    assert [i.name for i in again.items] == ["tea", "milk", "jam"]
    assert [i.position for i in again.items] == [0, 1, 2]
    assert (
        again.items[0].id == tea.id and again.items[0].line_total_minor == 400
    )  # updated in place
    assert again.items[0].created_at == tea.created_at
    assert svc.transactions.reconcile_report(txn.id).difference_minor == 1000 - 950
    assert svc.transactions._uow
    conn = svc._database.connection
    assert conn.execute("SELECT deleted_at FROM item WHERE id = ?", (bread.id,)).fetchone()[0]


def test_save_items_can_patch_the_transaction_in_the_same_step(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=[item("a", 600), item("b", 400)])
    a, b = svc.transactions.get(txn.id).items
    # Lowering the amount alone would be refused; together with lower items it is fine.
    saved = svc.transactions.save_items(
        txn.id,
        [ItemDraft(item("a", 300), item_id=a.id), ItemDraft(item("b", 200), item_id=b.id)],
        TransactionPatch(amount_minor=500, note="shrunk"),
    )
    assert saved.transaction.amount_minor == 500 and saved.transaction.note == "shrunk"
    assert svc.transactions.reconcile_report(txn.id).is_reconciled


def test_save_items_is_atomic(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 1000, items=[item("a", 600), item("b", 400)])
    a, _b = svc.transactions.get(txn.id).items
    with pytest.raises(ReconciliationError):  # over-allocated: nothing may change
        svc.transactions.save_items(
            txn.id,
            [ItemDraft(item("a", 600), item_id=a.id), ItemDraft(item("c", 999))],
            TransactionPatch(note="should not stick"),
        )
    after = svc.transactions.get(txn.id)
    assert [i.name for i in after.items] == ["a", "b"]
    assert after.transaction.note is None
    with pytest.raises(ValidationError):  # a bad row late in the list also rolls back the rest
        svc.transactions.save_items(
            txn.id,
            [ItemDraft(item("a", 100), item_id=a.id), ItemDraft(item("x", 50, unit="furlong"))],
        )
    assert [i.line_total_minor for i in svc.transactions.get(txn.id).items] == [600, 400]
    with pytest.raises(NotFoundError):
        svc.transactions.save_items(txn.id, [ItemDraft(item("a", 1), item_id="nope")])


def test_save_items_to_empty_removes_everything(svc: Services) -> None:
    acc = make_account(svc)
    txn = make_txn(svc, acc, 500, items=[item("a", 500)])
    assert svc.transactions.save_items(txn.id, []).items == ()
    assert svc.transactions.reconcile_report(txn.id).item_count == 0
