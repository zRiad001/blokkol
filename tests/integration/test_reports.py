"""M4: ReportService (summary, product price history, cheapest vendor, group totals)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import Period
from factories import item, make_account, make_txn

OCT = Period.month(2026, 10)


def at(day: int, month: int = 10) -> datetime:
    return datetime(2026, month, day, 12, 0, tzinfo=UTC)


def rows_by_label(report) -> dict[str, tuple[int, int]]:  # type: ignore[no-untyped-def]
    return {r.label: (r.income_minor, r.spending_minor) for r in report.rows}


def test_summary_by_vendor_and_totals(svc: Services) -> None:
    acc = make_account(svc)
    lidl = svc.catalog.upsert_vendor("Lidl")
    aldi = svc.catalog.upsert_vendor("Aldi")
    make_txn(svc, acc, 1000, vendor_id=lidl.id, occurred_at=at(2))
    make_txn(svc, acc, 500, vendor_id=lidl.id, occurred_at=at(9))
    make_txn(svc, acc, 700, vendor_id=aldi.id, occurred_at=at(3))
    make_txn(svc, acc, 250000, direction="in", occurred_at=at(1))
    make_txn(svc, acc, 999, vendor_id=lidl.id, occurred_at=at(5, month=11))  # outside the period
    report = svc.reports.summary(OCT, "vendor")
    assert rows_by_label(report) == {"Lidl": (0, 1500), "Aldi": (0, 700), "(none)": (250000, 0)}
    (total,) = report.totals
    assert (total.income_minor, total.spending_minor, total.net_minor) == (250000, 2200, 247800)
    assert total.transaction_count == 4
    assert [r.label for r in report.rows][:2] == ["Lidl", "Aldi"]  # biggest spend first


def test_summary_by_month(svc: Services) -> None:
    acc = make_account(svc)
    make_txn(svc, acc, 100, occurred_at=at(5, 9))
    make_txn(svc, acc, 200, occurred_at=at(5, 10))
    make_txn(svc, acc, 300, occurred_at=at(6, 10))
    report = svc.reports.summary(Period(date(2026, 9, 1), date(2026, 10, 31)), "month")
    assert rows_by_label(report) == {"2026-09": (0, 100), "2026-10": (0, 500)}


def test_summary_uses_the_local_date_not_the_utc_date(svc: Services) -> None:
    from datetime import timedelta, timezone

    acc = make_account(svc)
    # 00:30 on 1 Nov in UTC+2 is 22:30 on 31 Oct UTC, but the user lived it on 1 Nov.
    late = datetime(2026, 11, 1, 0, 30, tzinfo=timezone(timedelta(hours=2)))
    make_txn(svc, acc, 100, occurred_at=late)
    assert svc.reports.summary(Period.month(2026, 10), "month").rows == ()
    assert rows_by_label(svc.reports.summary(Period.month(2026, 11), "month")) == {
        "2026-11": (0, 100)
    }


def test_transfers_are_excluded_unless_asked(svc: Services) -> None:
    a, b = make_account(svc, "A"), make_account(svc, "B")
    make_txn(svc, a, 5000, direction="transfer", transfer_account_id=b.id, occurred_at=at(2))
    make_txn(svc, a, 300, occurred_at=at(3))
    default = svc.reports.summary(OCT, "month")
    assert (default.totals[0].spending_minor, default.totals[0].transfer_minor) == (300, 0)
    with_transfers = svc.reports.summary(OCT, "month", include_transfers=True)
    assert with_transfers.totals[0].transfer_minor == 5000
    assert with_transfers.totals[0].spending_minor == 300  # still not spending


def test_scheduled_transactions_are_not_history(svc: Services) -> None:
    acc = make_account(svc)
    make_txn(svc, acc, 400, status="scheduled", occurred_at=at(2))
    make_txn(svc, acc, 100, occurred_at=at(3))
    assert svc.reports.summary(OCT, "month").totals[0].spending_minor == 100


def test_currencies_are_never_mixed(svc: Services) -> None:
    eur, usd = make_account(svc, "E", "EUR"), make_account(svc, "U", "USD")
    make_txn(svc, eur, 100, occurred_at=at(2))
    make_txn(svc, usd, 900, occurred_at=at(3))
    report = svc.reports.summary(OCT, "month")
    assert {(t.currency, t.spending_minor) for t in report.totals} == {("EUR", 100), ("USD", 900)}
    assert len(report.rows) == 2


def test_category_summary_resolves_item_categories_at_query_time(svc: Services) -> None:
    acc = make_account(svc)
    groceries = svc.catalog.upsert_category("Groceries")
    household = svc.catalog.upsert_category("Household")
    # 2 items inherit Groceries, 1 item is Household, 100 is a bag fee (adjustment 100).
    make_txn(
        svc,
        acc,
        1400,
        category_id=groceries.id,
        adjustment_minor=100,
        occurred_at=at(4),
        items=[
            item("Milk", 300),
            item("Bread", 400),
            item("Sponge", 600, category_id=household.id),
        ],
    )
    make_txn(svc, acc, 250, category_id=groceries.id, occurred_at=at(6))  # no items
    make_txn(svc, acc, 90, occurred_at=at(7))  # uncategorised
    report = svc.reports.summary(OCT, "category")
    assert rows_by_label(report) == {
        "Groceries": (0, 300 + 400 + 100 + 250),  # inherited items + bag fee + plain txn
        "Household": (0, 600),
        "(none)": (0, 90),
    }
    assert report.totals[0].spending_minor == 1400 + 250 + 90  # nothing lost or double counted
    by_label = {r.label: r.transaction_count for r in report.rows}
    assert by_label["Groceries"] == 2


def test_group_summary_and_spending_in_group(svc: Services) -> None:
    acc = make_account(svc)
    trip = svc.catalog.upsert_group("Rome trip", "trip")
    make_txn(svc, acc, 12000, group_id=trip.id, occurred_at=at(2))
    make_txn(svc, acc, 3000, group_id=trip.id, occurred_at=at(3))
    make_txn(svc, acc, 500, group_id=trip.id, direction="in", occurred_at=at(4))  # a refund
    make_txn(svc, acc, 999, occurred_at=at(5))
    by_group = svc.reports.summary(OCT, "group")
    assert rows_by_label(by_group)["Rome trip"] == (500, 15000)
    summary = svc.reports.spending_in_group(trip.id)
    assert summary.name == "Rome trip"
    (totals,) = summary.totals
    assert (totals.income_minor, totals.spending_minor, totals.transaction_count) == (500, 15000, 3)
    with pytest.raises(NotFoundError):
        svc.reports.spending_in_group("missing")


def test_summary_rejects_unknown_grouping(svc: Services) -> None:
    with pytest.raises(ValidationError):
        svc.reports.summary(OCT, "colour")  # type: ignore[arg-type]


# --- price history across vendors (acceptance: correct per-kg history) -------


def buy(svc: Services, acc, vendor, product, day, qty_milli, unit, total_minor):  # type: ignore[no-untyped-def]
    return make_txn(
        svc,
        acc,
        total_minor,
        vendor_id=vendor.id,
        occurred_at=at(day),
        items=[
            item(
                "Flour",
                total_minor,
                product_id=product.id,
                unit=unit,
                quantity_milli=qty_milli,
            )
        ],
    )


def test_product_price_history_per_kilo_across_two_vendors(svc: Services) -> None:
    acc = make_account(svc)
    lidl = svc.catalog.upsert_vendor("Lidl")
    aldi = svc.catalog.upsert_vendor("Aldi")
    flour = svc.catalog.upsert_product("Flour", "kg")
    buy(svc, acc, lidl, flour, 2, 1_500_000, "g", 300)  # 1500 g for 3.00  -> 2.00/kg
    buy(svc, acc, aldi, flour, 5, 2000, "kg", 380)  # 2 kg for 3.80      -> 1.90/kg
    buy(svc, acc, lidl, flour, 20, 1000, "kg", 180)  # 1 kg for 1.80     -> 1.80/kg (later)

    history = svc.reports.product_price_history(flour.id)
    assert [(p.vendor_name, round(p.paid_minor_per_base_unit)) for p in history] == [
        ("Lidl", 200),
        ("Aldi", 190),
        ("Lidl", 180),
    ]
    assert all(p.base_unit == "kg" and p.currency == "EUR" for p in history)
    assert history[0].base_quantity == pytest.approx(1.5)

    cheapest = svc.reports.cheapest_vendor_for(flour.id, date(2026, 10, 1))
    assert [(v.vendor_name, round(v.latest_paid_minor_per_base_unit)) for v in cheapest] == [
        ("Lidl", 180),  # Lidl's latest price beat Aldi's
        ("Aldi", 190),
    ]
    assert cheapest[0].samples == 2
    assert round(cheapest[0].lowest_paid_minor_per_base_unit) == 180

    recent = svc.reports.cheapest_vendor_for(flour.id, date(2026, 10, 10))
    assert [v.vendor_name for v in recent] == ["Lidl"]  # only the 20 Oct purchase counts
    assert svc.reports.product_price_history(flour.id, date(2026, 10, 10))[
        0
    ].occurred_at.startswith("2026-10-20")


def test_list_price_vs_paid_price(svc: Services) -> None:
    acc = make_account(svc)
    milk = svc.catalog.upsert_product("Milk", "l")
    make_txn(
        svc,
        acc,
        180,
        items=[
            item("Milk", 240, product_id=milk.id, unit="l", quantity_milli=2000, discount_minor=60)
        ],
    )
    (point,) = svc.reports.product_price_history(milk.id)
    assert point.list_minor_per_base_unit == pytest.approx(120)  # 2.40 for 2 l
    assert point.paid_minor_per_base_unit == pytest.approx(90)  # after the 0.60 discount


def test_vendorless_purchases_and_unknown_products(svc: Services) -> None:
    acc = make_account(svc)
    rice = svc.catalog.upsert_product("Rice", "kg")
    make_txn(svc, acc, 200, items=[item("Rice", 200, product_id=rice.id, unit="kg")])
    (point,) = svc.reports.cheapest_vendor_for(rice.id, date(2026, 1, 1))
    assert point.vendor_name == "(unknown vendor)"
    with pytest.raises(NotFoundError):
        svc.reports.product_price_history("missing")
