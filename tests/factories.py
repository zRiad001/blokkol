"""One-line builders for accounts, transactions and items used across tests."""

from __future__ import annotations

from datetime import UTC, datetime

from blokkol.bootstrap import Services
from blokkol.core.domain.models import Account, NewItem, NewTransaction, Transaction

NOON = datetime(2026, 10, 10, 12, 0, tzinfo=UTC)


def make_account(svc: Services, name: str = "Main", currency: str = "EUR") -> Account:
    return svc.catalog.add_account(name, "bank", currency)


def make_txn(
    svc: Services,
    account: Account,
    amount_minor: int = 2340,
    *,
    items: list[NewItem] | None = None,
    **fields: object,
) -> Transaction:
    new = NewTransaction(
        account_id=account.id,
        direction=fields.pop("direction", "out"),  # type: ignore[arg-type]
        amount_minor=amount_minor,
        occurred_at=fields.pop("occurred_at", NOON),  # type: ignore[arg-type]
        **fields,  # type: ignore[arg-type]
    )
    return svc.transactions.add_transaction(new, items or [])


def item(name: str = "Thing", list_price_minor: int = 100, **fields: object) -> NewItem:
    return NewItem(name=name, list_price_minor=list_price_minor, **fields)  # type: ignore[arg-type]
