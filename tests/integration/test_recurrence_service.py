"""M4: RecurrenceService (rule 7: idempotent, scheduled -> posted)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import NewTransaction, TransactionPatch, TxnFilter
from factories import make_account

RENT = "FREQ=MONTHLY;BYMONTHDAY=1"


def _rent(svc: Services, **fields: object):  # type: ignore[no-untyped-def]
    acc = make_account(svc)
    vendor = svc.catalog.upsert_vendor("Landlord")
    category = svc.catalog.upsert_category("Rent")
    template = NewTransaction(
        account_id=acc.id,
        direction="out",
        amount_minor=65000,
        occurred_at=datetime(2026, 1, 1, tzinfo=UTC),
        vendor_id=vendor.id,
        category_id=category.id,
        method="direct_debit",
    )
    rec = svc.recurrence.create_recurrence(
        template,
        RENT,
        date(2026, 1, 1),
        label="Rent",
        **fields,  # type: ignore[arg-type]
    )
    return acc, rec


def _scheduled(svc: Services):  # type: ignore[no-untyped-def]
    return svc.transactions.search(TxnFilter(status="scheduled"), limit=None)


def test_create_makes_the_first_scheduled_occurrence(svc: Services) -> None:
    _, rec = _rent(svc)
    first = _scheduled(svc)
    assert len(first) == 1
    assert first[0].status == "scheduled"
    assert first[0].recurrence_id == rec.id
    assert first[0].occurred_at == "2026-01-01T00:00:00Z"
    assert rec.expected_amount_minor == 65000
    assert rec.currency == "EUR"


def test_generate_is_idempotent(svc: Services) -> None:
    _rent(svc)
    first_run = svc.recurrence.generate_scheduled(date(2026, 6, 30))
    assert [t.occurred_at[:10] for t in first_run] == [
        "2026-02-01",
        "2026-03-01",
        "2026-04-01",
        "2026-05-01",
        "2026-06-01",
    ]
    assert svc.recurrence.generate_scheduled(date(2026, 6, 30)) == []  # nothing new
    assert len(_scheduled(svc)) == 6  # no duplicates
    more = svc.recurrence.generate_scheduled(date(2026, 8, 31))
    assert [t.occurred_at[:10] for t in more] == ["2026-07-01", "2026-08-01"]
    assert len(_scheduled(svc)) == 8


def test_generated_transactions_copy_the_template(svc: Services) -> None:
    acc, rec = _rent(svc)
    generated = svc.recurrence.generate_scheduled(date(2026, 2, 28))[0]
    assert generated.account_id == acc.id
    assert generated.recurrence_id == rec.id
    assert (generated.amount_minor, generated.direction, generated.method) == (
        65000,
        "out",
        "direct_debit",
    )
    assert generated.vendor_id and generated.category_id


def test_ends_on_stops_generation(svc: Services) -> None:
    _rent(svc, ends_on=date(2026, 3, 15))
    svc.recurrence.generate_scheduled(date(2026, 12, 31))
    assert len(_scheduled(svc)) == 3  # Jan, Feb, Mar


def test_confirm_posts_and_allows_editing_amount_and_date(svc: Services) -> None:
    _rent(svc)
    feb = svc.recurrence.generate_scheduled(date(2026, 2, 28))[0]
    posted = svc.recurrence.confirm_scheduled(
        feb.id,
        TransactionPatch(amount_minor=65500, occurred_at=datetime(2026, 2, 3, 9, 0, tzinfo=UTC)),
    )
    assert posted.status == "posted"
    assert posted.amount_minor == 65500
    assert posted.occurred_at == "2026-02-03T09:00:00Z"
    with pytest.raises(ValidationError):
        svc.recurrence.confirm_scheduled(feb.id)  # already posted


def test_confirming_with_a_moved_date_does_not_resurrect_the_old_date(svc: Services) -> None:
    _rent(svc)
    svc.recurrence.generate_scheduled(date(2026, 2, 28))
    jan = next(t for t in _scheduled(svc) if t.occurred_at.startswith("2026-01-01"))
    svc.recurrence.confirm_scheduled(
        jan.id, TransactionPatch(occurred_at=datetime(2026, 1, 3, tzinfo=UTC))
    )
    assert svc.recurrence.generate_scheduled(date(2026, 2, 28)) == []
    assert len(svc.transactions.search(limit=None)) == 2


def test_a_deleted_occurrence_is_not_regenerated(svc: Services) -> None:
    _rent(svc)
    svc.recurrence.generate_scheduled(date(2026, 3, 31))
    march = next(t for t in _scheduled(svc) if t.occurred_at.startswith("2026-03-01"))
    svc.transactions.delete_transaction(march.id)
    assert svc.recurrence.generate_scheduled(date(2026, 3, 31)) == []
    assert len(_scheduled(svc)) == 2


def test_two_recurrences_do_not_interfere(svc: Services) -> None:
    _rent(svc)
    acc = svc.catalog.find_account("Main")
    svc.recurrence.create_recurrence(
        NewTransaction(acc.id, "in", 200000, datetime(2026, 1, 25, tzinfo=UTC)),
        "FREQ=MONTHLY;BYMONTHDAY=25",
        date(2026, 1, 25),
        label="Salary",
    )
    svc.recurrence.generate_scheduled(date(2026, 3, 31))
    assert len(_scheduled(svc)) == 6
    assert len(svc.recurrence.list_recurrences()) == 2


def test_validation(svc: Services) -> None:
    acc = make_account(svc)
    template = NewTransaction(acc.id, "out", 100, datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(ValidationError):
        svc.recurrence.create_recurrence(template, "garbage", date(2026, 1, 1))
    with pytest.raises(ValidationError):
        svc.recurrence.create_recurrence(template, RENT, date(2026, 5, 1), ends_on=date(2026, 4, 1))
    ghost = NewTransaction("missing", "out", 100, datetime(2026, 1, 1, tzinfo=UTC))
    with pytest.raises(NotFoundError):
        svc.recurrence.create_recurrence(ghost, RENT, date(2026, 1, 1))
    assert svc.recurrence.list_recurrences() == []  # failed creations leave nothing behind
    assert svc.transactions.search(limit=None) == []
    with pytest.raises(NotFoundError):
        svc.recurrence.confirm_scheduled("missing")
