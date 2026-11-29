"""Composition root: builds the services from a database path.

``apps/*`` import this module and ``blokkol.core`` only, never ``blokkol.adapters``
(AGENTS.md section 15.1). ``core`` and ``adapters`` must not import this module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from blokkol.adapters.importers.csv_import import CsvImporter
from blokkol.adapters.storage_sqlite.db import Database
from blokkol.adapters.storage_sqlite.unit_of_work import SqliteUnitOfWork
from blokkol.core.domain.models import ImportResult
from blokkol.core.domain.timeutil import utc_now
from blokkol.core.services.catalog import CatalogService
from blokkol.core.services.recurrence import RecurrenceService
from blokkol.core.services.reports import ReportService
from blokkol.core.services.transactions import TransactionService


@dataclass
class Services:
    """Everything an app needs. Call :meth:`close` when done."""

    catalog: CatalogService
    transactions: TransactionService
    recurrence: RecurrenceService
    reports: ReportService
    _database: Database
    _importer: CsvImporter

    def import_csv(self, csv_path: Path, mapping_path: Path) -> ImportResult:
        return self._importer.import_file(csv_path, mapping_path)

    def close(self) -> None:
        self._database.close()

    def __enter__(self) -> Services:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def open_services(db_path: str | Path, *, clock: Callable[[], datetime] = utc_now) -> Services:
    """Open (creating and migrating if needed) the database and wire the services."""
    if str(db_path) != ":memory:":
        Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    database = Database(db_path)

    def uow() -> SqliteUnitOfWork:
        return SqliteUnitOfWork(database)

    transactions = TransactionService(uow, clock)
    catalog = CatalogService(uow, clock)
    return Services(
        catalog=catalog,
        transactions=transactions,
        recurrence=RecurrenceService(uow, transactions, clock),
        reports=ReportService(uow),
        _database=database,
        _importer=CsvImporter(transactions, catalog),
    )
