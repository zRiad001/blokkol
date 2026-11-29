"""M5: GUI views driven headlessly through a fake host (no window needed).

Skipped when Flet is not installed (``pip install blokkol[gui]``).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

pytest.importorskip("flet")

import flet as ft

from blokkol.apps.gui import strings as S
from blokkol.apps.gui.host import Formatter
from blokkol.apps.gui.views.catalog import CatalogView
from blokkol.apps.gui.views.edit import EditTransactionView
from blokkol.apps.gui.views.reports import ReportsView
from blokkol.apps.gui.views.transactions import TransactionsView, recent_months
from blokkol.bootstrap import Services


class FakeHost:
    def __init__(self) -> None:
        self.toasts: list[tuple[str, bool]] = []
        self.navigations: list[tuple[str, dict[str, Any]]] = []
        self.updates = 0

    def update(self) -> None:
        self.updates += 1

    def toast(self, message: str, *, error: bool = False) -> None:
        self.toasts.append((message, error))

    def confirm(self, title: str, message: str, on_yes: Callable[[], None]) -> None:
        on_yes()  # the user always says yes

    def navigate(self, screen: str, **params: Any) -> None:
        self.navigations.append((screen, params))


@pytest.fixture
def host() -> FakeHost:
    return FakeHost()


@pytest.fixture
def app(svc: Services) -> Services:
    svc.catalog.add_account("Main", "bank", "EUR")
    svc.catalog.add_account("Cash", "cash", "EUR")
    return svc


def new_editor(svc: Services, host: FakeHost, txn_id: str | None = None) -> EditTransactionView:
    view = EditTransactionView(svc, host, Formatter(svc), txn_id)
    view.build()
    view.on_show()
    return view


def fill_row(
    row: Any, name: str, price: str, discount: str = "", qty: str = "1", unit: str = "-"
) -> None:
    row.name.value, row.list_price.value, row.discount.value = name, price, discount
    row.qty.value, row.unit.value = qty, unit


def type_amount(view: EditTransactionView, amount: str, adjustment: str = "") -> None:
    view.amount.value = amount
    view.adjustment.value = adjustment
    view._on_change()


# --- add a transaction with items; the indicator turns green -----------------


def test_add_transaction_with_items_and_watch_the_indicator(app: Services, host: FakeHost) -> None:
    view = new_editor(app, host)
    assert view.indicator_state == "no_items"

    type_amount(view, "15.80", "-1.00")
    view.vendor.value, view.category.value = "Lidl", "Groceries"
    view.tags.value = "weekly, food"

    first = view.add_row()
    fill_row(first, "Milk 1L", "1.20", "0.20", qty="2", unit="l")
    view._on_change()
    assert view.indicator_state == "under"  # 1.00 of 16.80 allocated
    assert view.allocate_button.visible
    assert view.indicator_icon.color == ft.Colors.AMBER_700

    for name, price in (("Bread", "2.50"), ("Apples", "3.00"), ("Cheese", "4.30")):
        fill_row(view.add_row(), name, price)
    view._on_change()
    assert view.indicator_state == "under"
    fill_row(view.add_row(), "Coffee", "6.00")
    view._on_change()

    assert view.indicator_state == "balanced"  # 16.80 - 1.00 coupon = 15.80
    assert view.indicator_icon.color == ft.Colors.GREEN_700
    assert view.indicator_text.value == S.RECONCILE_OK
    assert not view.allocate_button.visible

    view.save()
    assert host.toasts == [(S.SAVED, False)]
    assert host.navigations[-1] == ("transactions", {})

    (txn,) = app.transactions.search()
    full = app.transactions.get(txn.id)
    assert (txn.amount_minor, txn.adjustment_minor) == (1580, -100)
    assert [i.name for i in full.items] == ["Milk 1L", "Bread", "Apples", "Cheese", "Coffee"]
    assert full.items[0].line_total_minor == 100 and full.items[0].unit == "l"
    assert app.transactions.reconcile_report(txn.id).is_reconciled
    assert len(txn.tag_ids) == 2


def test_indicator_states_over_and_invalid(app: Services, host: FakeHost) -> None:
    view = new_editor(app, host)
    type_amount(view, "10")
    fill_row(view.add_row(), "Too much", "12.50")
    view._on_change()
    assert view.indicator_state == "over"
    assert view.indicator_icon.color == ft.Colors.RED_700
    assert "2.50 EUR" in view.indicator_text.value

    view.save()  # the service refuses to over-allocate and the view reports it
    assert host.toasts and host.toasts[-1][1] is True
    assert app.transactions.search() == []

    type_amount(view, "ten")
    assert view.indicator_state == "invalid"


def test_allocate_remainder_closes_the_gap(app: Services, host: FakeHost) -> None:
    view = new_editor(app, host)
    type_amount(view, "20.00")
    fill_row(view.add_row(), "Soap", "4.00")
    view._on_change()
    assert view.indicator_state == "under"
    view.allocate_remainder()
    assert view.indicator_state == "balanced"
    assert view.rows[-1].name.value == S.UNALLOCATED_NAME
    assert view.rows[-1].list_price.value == "16.00"
    view.save()
    (txn,) = app.transactions.search()
    assert app.transactions.reconcile_report(txn.id).is_reconciled


def test_saving_under_allocated_is_allowed_like_incremental_entry(
    app: Services, host: FakeHost
) -> None:
    view = new_editor(app, host)
    type_amount(view, "20.00")
    fill_row(view.add_row(), "Soap", "4.00")
    view.save()
    (txn,) = app.transactions.search()
    assert app.transactions.reconcile_report(txn.id).difference_minor == 1600


def test_transfer_shows_destination_and_validates_it(app: Services, host: FakeHost) -> None:
    view = new_editor(app, host)
    view.account.value = app.catalog.find_account("Main").id
    assert not view.to_account.visible
    view.direction.value = "transfer"
    view._on_direction()
    assert view.to_account.visible
    type_amount(view, "50")
    view.save()
    assert host.toasts[-1][1] is True  # destination missing
    view.to_account.value = app.catalog.find_account("Cash").id
    view.save()
    (txn,) = app.transactions.search()
    assert txn.direction == "transfer"


def test_missing_amount_and_unnamed_item_are_reported(app: Services, host: FakeHost) -> None:
    view = new_editor(app, host)
    view.save()
    assert "enter an amount" in host.toasts[-1][0]
    type_amount(view, "5")
    view.add_row()
    view.save()
    assert "needs a name" in host.toasts[-1][0]


def test_without_accounts_the_screen_says_so(svc: Services, host: FakeHost) -> None:
    view = EditTransactionView(svc, host, Formatter(svc))
    texts = [c.value for c in view.build().controls if isinstance(c, ft.Text)]
    assert S.NO_ACCOUNTS in texts


# --- edit and delete an existing transaction ---------------------------------


def test_edit_loads_saves_and_deletes(app: Services, host: FakeHost) -> None:
    create = new_editor(app, host)
    type_amount(create, "10.00")
    fill_row(create.add_row(), "A", "6.00")
    fill_row(create.add_row(), "B", "4.00")
    create.save()
    (txn,) = app.transactions.search()

    view = new_editor(app, host, txn.id)
    assert view.amount.value == "10.00" and len(view.rows) == 2
    assert view.indicator_state == "balanced"

    view.amount.value = "9.00"
    view._on_change()
    assert view.indicator_state == "over"  # items still add up to 10.00
    view.remove_row(view.rows[1])  # drop B (4.00)
    view.rows[0].list_price.value = "9.00"
    view._on_change()
    assert view.indicator_state == "balanced"
    view.note.value = "edited"
    view.save()

    after = app.transactions.get(txn.id)
    assert after.transaction.amount_minor == 900 and after.transaction.note == "edited"
    assert [(i.name, i.line_total_minor) for i in after.items] == [("A", 900)]
    assert after.items[0].id == view.rows[0].item_id  # updated in place

    view.ask_delete()
    assert app.transactions.search() == []
    assert host.toasts[-1] == (S.DELETED, False)


# --- transactions list -------------------------------------------------------


def seed(svc: Services) -> None:
    from datetime import UTC, datetime

    from factories import item, make_txn

    main = svc.catalog.find_account("Main")
    lidl = svc.catalog.upsert_vendor("Lidl")
    cat = svc.catalog.upsert_category("Groceries")
    make_txn(svc, main, 1500, vendor_id=lidl.id, category_id=cat.id, occurred_at=_this_month(2),
             items=[item("Flour", 1500)])  # fmt: skip
    make_txn(svc, main, 99900, direction="in", note="salary", occurred_at=_this_month(1))
    _ = (UTC, datetime)


def _this_month(day: int):  # type: ignore[no-untyped-def]
    from datetime import UTC, date, datetime

    today = date.today()
    return datetime(today.year, today.month, day, 12, 0, tzinfo=UTC)


def test_transactions_list_and_filters(app: Services, host: FakeHost) -> None:
    seed(app)
    view = TransactionsView(app, host, Formatter(app))
    view.build()
    view.on_show()
    assert len(view.rows.controls) == 2
    assert not view.empty.visible
    first = view.rows.controls[0]
    assert "Lidl" in first.title.value and first.trailing.value == "-15.00 EUR"

    view.direction.value = "in"
    view.refresh()
    assert len(view.shown) == 1 and view.shown[0].note == "salary"
    view.direction.value = "all"
    view.search.value = "flour"  # matches an item name
    view.refresh()
    assert len(view.shown) == 1
    view.search.value = "zzz"
    view.refresh()
    assert view.rows.controls == [] and view.empty.visible

    view.search.value = ""
    view.month.value = recent_months(__import__("datetime").date.today())[1].start.strftime("%Y-%m")
    view.refresh()
    assert view.shown == []  # last month has nothing

    view.search.value, view.month.value = "", "all"
    view.refresh()
    view.rows.controls[0].on_click(None)
    assert host.navigations[-1][0] == "edit"


# --- reports -----------------------------------------------------------------


def test_monthly_summary_and_price_history(app: Services, host: FakeHost) -> None:
    seed(app)
    flour = app.catalog.upsert_product("Flour", "kg")
    from factories import item, make_txn

    lidl = app.catalog.upsert_vendor("Lidl")
    make_txn(
        app, app.catalog.find_account("Main"), 300, vendor_id=lidl.id, occurred_at=_this_month(3),
        items=[item("Flour", 300, product_id=flour.id, unit="g", quantity_milli=1_500_000)],
    )  # fmt: skip

    view = ReportsView(app, host, Formatter(app))
    view.build()
    view.on_show()
    titles = [c.title.value for c in view.summary.controls]
    assert "Groceries" in titles and S.TOTAL in titles  # categories from the seeded data

    view.group_by.value = "vendor"
    view.refresh()
    rows = {c.title.value: c.trailing.value for c in view.summary.controls}
    assert rows["Lidl"] == "-18.00 EUR"
    assert rows[S.TOTAL] == "-18.00 EUR"  # the 999.00 income is not spending

    view.product.value = flour.id
    view.refresh_product()
    assert [t.trailing.value for t in view.history.controls] == ["2.00 EUR/kg"]
    assert any(isinstance(c, ft.Text) for c in view.cheapest.controls)


def test_empty_reports_say_so(app: Services, host: FakeHost) -> None:
    view = ReportsView(app, host, Formatter(app))
    view.build()
    view.on_show()
    assert view.summary.controls[0].value == S.NO_DATA


# --- catalog -----------------------------------------------------------------


def test_catalog_add_each_kind(svc: Services, host: FakeHost) -> None:
    view = CatalogView(svc, host)
    view.build()
    view.on_show()

    def add(kind: str, name: str) -> None:
        view.kind.selected = [kind]
        view.refresh()
        view.name.value = name
        view.add()

    add("accounts", "Savings")
    add("vendors", "Lidl")
    add("categories", "Food")
    view.parent.value = svc.catalog.find_category("Food").id
    add("categories", "Fruit")
    add("products", "Milk")
    add("groups", "Rome trip")
    assert [a.name for a in svc.catalog.list_accounts()] == ["Savings"]
    assert svc.catalog.find_category("Fruit").parent_id == svc.catalog.find_category("Food").id
    assert svc.catalog.find_product("Milk").base_unit in {"kg", "l", "piece", "pack"}
    assert svc.catalog.find_group("Rome trip")
    assert all(not err for _, err in host.toasts)

    view.kind.selected = ["accounts"]
    view.refresh()
    view.name.value = "savings"  # duplicate: reported, not raised
    view.add()
    assert host.toasts[-1][1] is True
    assert len(view.listing.controls) == 1
