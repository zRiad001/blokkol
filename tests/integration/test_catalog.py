"""M2: CatalogService (accounts, vendors, categories, products, groups, tags)."""

from __future__ import annotations

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import NotFoundError, ValidationError


def test_add_account_validates_currency_kind_and_name(svc: Services) -> None:
    acc = svc.catalog.add_account("  Main   account ", "bank", "eur")
    assert (acc.name, acc.currency) == ("Main account", "EUR")  # whitespace and case normalised
    assert [a.name for a in svc.catalog.list_accounts()] == ["Main account"]
    with pytest.raises(ValidationError):
        svc.catalog.add_account("x", "bank", "XXX")
    with pytest.raises(ValidationError):
        svc.catalog.add_account("x", "piggybank", "EUR")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        svc.catalog.add_account("   ", "bank", "EUR")
    with pytest.raises(ValidationError):
        svc.catalog.add_account("MAIN ACCOUNT", "cash", "EUR")  # names are unique, case-insensitive


def test_find_account_by_name_or_id(svc: Services) -> None:
    acc = svc.catalog.add_account("Main", "bank", "EUR")
    assert svc.catalog.find_account("main").id == acc.id
    assert svc.catalog.find_account(acc.id).id == acc.id
    with pytest.raises(NotFoundError):
        svc.catalog.find_account("nope")


def test_currency_exponents(svc: Services) -> None:
    assert svc.catalog.exponent("EUR") == 2
    assert svc.catalog.exponent("jpy") == 0
    with pytest.raises(ValidationError):
        svc.catalog.exponent("XXX")
    assert "EUR" in {c.code for c in svc.catalog.list_currencies()}
    assert {"kg", "g", "l", "ml", "piece", "pack"} <= {u.code for u in svc.catalog.list_units()}


def test_upsert_is_idempotent_and_case_insensitive(svc: Services) -> None:
    first = svc.catalog.upsert_vendor("Lidl")
    again = svc.catalog.upsert_vendor("  lidl ")
    assert first.id == again.id
    assert len(svc.catalog.list_vendors()) == 1
    assert svc.catalog.upsert_tag("Organic").id == svc.catalog.upsert_tag("organic").id
    assert svc.catalog.upsert_group("Rome").id == svc.catalog.upsert_group("ROME").id


def test_upsert_updates_kind_only_when_given(svc: Services) -> None:
    vendor = svc.catalog.upsert_vendor("Lidl", kind="supermarket")
    assert svc.catalog.upsert_vendor("Lidl").kind == "supermarket"  # None does not overwrite
    assert svc.catalog.upsert_vendor("Lidl", kind="discounter").kind == "discounter"
    assert svc.catalog.list_vendors()[0].id == vendor.id


def test_autocomplete_text_filter(svc: Services) -> None:
    for name in ("Lidl", "Aldi", "Albert Heijn"):
        svc.catalog.upsert_vendor(name)
    assert [v.name for v in svc.catalog.list_vendors("al")] == ["Albert Heijn", "Aldi"]
    assert svc.catalog.list_vendors("zzz") == []


def test_category_tree_and_same_name_under_different_parents(svc: Services) -> None:
    food = svc.catalog.upsert_category("Food")
    home = svc.catalog.upsert_category("Home")
    other_a = svc.catalog.upsert_category("Other", food.id)
    other_b = svc.catalog.upsert_category("Other", home.id)
    assert other_a.id != other_b.id
    assert svc.catalog.upsert_category("other", food.id).id == other_a.id
    with pytest.raises(NotFoundError):
        svc.catalog.upsert_category("x", "missing-parent")


def test_product_needs_a_known_base_unit(svc: Services) -> None:
    milk = svc.catalog.upsert_product("Milk", "l", brand="Farm")
    assert svc.catalog.upsert_product("milk", "l").id == milk.id
    assert svc.catalog.find_product("MILK").brand == "Farm"  # brand kept when not re-supplied
    with pytest.raises(ValidationError):
        svc.catalog.upsert_product("Rope", "furlong")
    with pytest.raises(ValidationError):
        svc.catalog.upsert_product("Milk", "kg")  # cannot change the unit family
    with pytest.raises(NotFoundError):
        svc.catalog.find_product("cheese")
    updated = svc.catalog.upsert_product("Milk", "l", brand="Better Farm")
    assert updated.brand == "Better Farm"


def test_names_match_case_insensitively_beyond_ascii(svc: Services) -> None:
    """SQLite's NOCASE only folds ASCII; Azerbaijani/Turkish/German names must dedupe too."""
    vendor = svc.catalog.upsert_vendor("Çörək Evi")
    assert svc.catalog.upsert_vendor("çörək evi").id == vendor.id
    assert svc.catalog.find_vendor("ÇÖRƏK EVİ".replace("İ", "i")).id == vendor.id
    assert svc.catalog.upsert_category("Ərzaq").id == svc.catalog.upsert_category("ərzaq").id
    assert (
        svc.catalog.upsert_group("Straße").id == svc.catalog.upsert_group("STRASSE").id
    )  # ß folds to ss
    assert svc.catalog.add_account("Əsas hesab", "bank", "EUR").name == "Əsas hesab"
    assert svc.catalog.find_account("əsas HESAB").name == "Əsas hesab"
    assert [v.name for v in svc.catalog.list_vendors("ÇÖRƏK")] == ["Çörək Evi"]
    assert len(svc.catalog.list_vendors()) == 1
