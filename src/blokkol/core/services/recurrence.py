"""Recurring transactions: rule storage and idempotent generation.

The ``recurrence`` table stores the schedule only (rrule, dates, expected amount).
Account, direction, vendor, category and so on live on the *template*: the
earliest-created transaction that carries the recurrence id. ``create_recurrence``
makes that template as the first scheduled occurrence, and ``generate_scheduled``
clones it for every later date.

Generation is idempotent. An occurrence date is skipped when a transaction of the
recurrence (soft-deleted ones included, so a deleted occurrence is not resurrected)
already sits on that date, or when it is not later than the latest existing
occurrence (so confirming an occurrence and moving its date does not make the
original date reappear).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime

from blokkol.core.domain import recurrence as rrules
from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import (
    UNSET,
    NewTransaction,
    Recurrence,
    Transaction,
    TransactionPatch,
)
from blokkol.core.domain.timeutil import date_at_midnight_utc, to_utc_string, utc_now
from blokkol.core.ids import new_id
from blokkol.core.ports import Repositories, UnitOfWorkFactory
from blokkol.core.services.transactions import TransactionService


class RecurrenceService:
    def __init__(
        self,
        uow_factory: UnitOfWorkFactory,
        transactions: TransactionService,
        clock: Callable[[], datetime] = utc_now,
        id_factory: Callable[[], str] = new_id,
    ) -> None:
        self._uow = uow_factory
        self._transactions = transactions
        self._clock = clock
        self._new_id = id_factory

    def create_recurrence(
        self,
        template: NewTransaction,
        rrule: str,
        starts_on: date,
        ends_on: date | None = None,
        label: str | None = None,
    ) -> Recurrence:
        """Store a schedule and create its first occurrence as a scheduled transaction.

        ``template`` supplies account, direction, amount, vendor, category, group,
        method and note; its ``occurred_at`` is ignored (``starts_on`` is used).
        """
        if ends_on is not None and ends_on < starts_on:
            raise ValidationError("ends_on is before starts_on")
        rrules.validate_rrule(rrule, starts_on)
        now = to_utc_string(self._clock())
        with self._uow() as r:
            account = r.accounts.get(template.account_id)
            if account is None:
                raise NotFoundError(f"account not found: {template.account_id}")
            recurrence = Recurrence(
                id=self._new_id(),
                rrule=rrule.strip(),
                starts_on=starts_on,
                ends_on=ends_on,
                expected_amount_minor=template.amount_minor,
                currency=template.currency or account.currency,
                label=label,
                created_at=now,
                updated_at=now,
            )
            r.recurrences.add(recurrence)
            self._transactions.add_transaction(
                replace(
                    template,
                    occurred_at=date_at_midnight_utc(starts_on),
                    recurrence_id=recurrence.id,
                    status="scheduled",
                )
            )
            return recurrence

    def list_recurrences(self) -> list[Recurrence]:
        with self._uow() as r:
            return r.recurrences.list()

    def generate_scheduled(self, until: date) -> list[Transaction]:
        """Create every missing scheduled occurrence up to ``until`` (inclusive).

        Returns only the transactions created by this call, so a second identical
        call returns an empty list.
        """
        created: list[Transaction] = []
        with self._uow() as r:
            for recurrence in r.recurrences.list():
                created.extend(self._generate_for(r, recurrence, until))
        return created

    def confirm_scheduled(
        self, txn_id: str, overrides: TransactionPatch | None = None
    ) -> Transaction:
        """Mark a scheduled transaction as posted, optionally editing amount/date/etc."""
        with self._uow() as r:
            txn = r.transactions.get(txn_id)
            if txn is None:
                raise NotFoundError(f"transaction not found: {txn_id}")
            if txn.status != "scheduled":
                raise ValidationError("only a scheduled transaction can be confirmed")
            patch = replace(overrides or TransactionPatch(), status="posted")
            if patch.status is UNSET:  # pragma: no cover - replace() always sets it
                raise AssertionError
            return self._transactions.update_transaction(txn_id, patch)

    # ---------------------------------------------------------------- internals

    def _generate_for(
        self, r: Repositories, recurrence: Recurrence, until: date
    ) -> list[Transaction]:
        template = r.transactions.first_for_recurrence(recurrence.id)
        if template is None:
            return []
        existing = r.transactions.recurrence_dates(recurrence.id)
        horizon = max(existing) if existing else None
        dates = rrules.occurrences(
            recurrence.rrule, recurrence.starts_on, until, recurrence.ends_on
        )
        amount = (
            recurrence.expected_amount_minor
            if recurrence.expected_amount_minor is not None
            else template.amount_minor
        )
        created: list[Transaction] = []
        for day in dates:
            if day in existing or (horizon is not None and day <= horizon):
                continue
            created.append(
                self._transactions.add_transaction(
                    NewTransaction(
                        account_id=template.account_id,
                        direction=template.direction,
                        amount_minor=amount,
                        occurred_at=date_at_midnight_utc(day),
                        currency=template.currency,
                        method=template.method,
                        vendor_id=template.vendor_id,
                        category_id=template.category_id,
                        group_id=template.group_id,
                        recurrence_id=recurrence.id,
                        transfer_account_id=template.transfer_account_id,
                        note=template.note,
                        status="scheduled",
                        tag_ids=template.tag_ids,
                    )
                )
            )
        return created
