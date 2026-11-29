"""CSV import driven by a TOML mapping file.

Mapping example::

    [file]
    delimiter = ","
    encoding = "utf-8"
    date_format = "%Y-%m-%d"        # strptime format of the date column
    decimal_separator = "."         # "," for 1.234,56 style numbers

    [defaults]
    account = "Checking"            # name or id; must already exist
    direction = "out"               # used when amounts are unsigned

    [options]
    signed_amount = true            # negative = money out, positive = money in

    [columns]
    date = "Date"
    amount = "Amount"
    vendor = "Payee"                # optional
    category = "Category"           # optional
    note = "Memo"                   # optional

Re-running an import is safe. Rows are matched against what is already stored
by a stable key (account + local date + amount + vendor + direction, hashed).
Because two genuine purchases can share that key, the importer counts: if the
file holds three rows with a key and the database already holds two, only the
third is imported.
"""

from __future__ import annotations

import csv
import hashlib
import tomllib
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from blokkol.core.domain.errors import BlokkolError, ValidationError
from blokkol.core.domain.models import Direction, ImportResult, NewTransaction, TxnFilter
from blokkol.core.domain.money import parse_decimal, to_minor
from blokkol.core.domain.timeutil import date_at_midnight_utc
from blokkol.core.services.catalog import CatalogService
from blokkol.core.services.transactions import TransactionService


@dataclass(frozen=True)
class CsvMapping:
    delimiter: str
    encoding: str
    date_format: str
    decimal_separator: str
    account: str
    default_direction: Direction
    signed_amount: bool
    date_column: str
    amount_column: str
    vendor_column: str | None
    category_column: str | None
    note_column: str | None

    @classmethod
    def load(cls, path: Path) -> CsvMapping:
        with path.open("rb") as handle:
            raw: dict[str, Any] = tomllib.load(handle)
        file_cfg = raw.get("file", {})
        defaults = raw.get("defaults", {})
        options = raw.get("options", {})
        columns = raw.get("columns", {})
        for required in ("date", "amount"):
            if required not in columns:
                raise ValidationError(f"mapping is missing [columns].{required}")
        if "account" not in defaults:
            raise ValidationError("mapping is missing [defaults].account")
        direction = defaults.get("direction", "out")
        if direction not in ("in", "out"):
            raise ValidationError("[defaults].direction must be 'in' or 'out'")
        return cls(
            delimiter=file_cfg.get("delimiter", ","),
            encoding=file_cfg.get("encoding", "utf-8"),
            date_format=file_cfg.get("date_format", "%Y-%m-%d"),
            decimal_separator=file_cfg.get("decimal_separator", "."),
            account=defaults["account"],
            default_direction=direction,
            signed_amount=bool(options.get("signed_amount", False)),
            date_column=columns["date"],
            amount_column=columns["amount"],
            vendor_column=columns.get("vendor"),
            category_column=columns.get("category"),
            note_column=columns.get("note"),
        )


@dataclass(frozen=True)
class _Row:
    day: date
    amount_minor: int
    direction: Direction
    vendor: str | None
    category: str | None
    note: str | None

    def key(self, account_id: str) -> str:
        raw = f"{account_id}|{self.day.isoformat()}|{self.amount_minor}|"
        raw += f"{(self.vendor or '').casefold()}|{self.direction}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CsvImporter:
    def __init__(self, transactions: TransactionService, catalog: CatalogService) -> None:
        self._transactions = transactions
        self._catalog = catalog

    def import_file(self, csv_path: Path, mapping_path: Path) -> ImportResult:
        mapping = CsvMapping.load(mapping_path)
        account = self._catalog.find_account(mapping.account)
        exponent = self._catalog.exponent(account.currency)
        rows, errors = self._read(csv_path, mapping, exponent)

        seen: Counter[str] = Counter()
        existing_cache: dict[str, int] = {}
        imported: list[str] = []
        skipped = 0
        for line_no, row in rows:
            key = row.key(account.id)
            seen[key] += 1
            if key not in existing_cache:
                existing_cache[key] = self._count_existing(account.id, row)
            if seen[key] <= existing_cache[key]:
                skipped += 1
                continue
            try:
                imported.append(self._add(account.id, row).id)
            except BlokkolError as exc:
                errors.append(f"line {line_no}: {exc}")
        return ImportResult(len(imported), skipped, tuple(imported), tuple(errors))

    # ------------------------------------------------------------------ helpers

    def _count_existing(self, account_id: str, row: _Row) -> int:
        candidates = self._transactions.search(
            TxnFilter(
                date_from=row.day,
                date_to=row.day,
                account_id=account_id,
                direction=row.direction,
                min_amount_minor=row.amount_minor,
                max_amount_minor=row.amount_minor,
            ),
            limit=None,
        )
        vendor_id = None
        if row.vendor:
            vendor_id = next(
                (
                    v.id
                    for v in self._catalog.list_vendors(row.vendor)
                    if v.name.casefold() == row.vendor.casefold()
                ),
                None,
            )
            if vendor_id is None:
                return 0
        return sum(1 for t in candidates if t.vendor_id == vendor_id)

    def _add(self, account_id: str, row: _Row) -> Any:
        vendor_id = self._catalog.upsert_vendor(row.vendor).id if row.vendor else None
        category_id = self._catalog.upsert_category(row.category).id if row.category else None
        return self._transactions.add_transaction(
            NewTransaction(
                account_id=account_id,
                direction=row.direction,
                amount_minor=row.amount_minor,
                occurred_at=date_at_midnight_utc(row.day),
                vendor_id=vendor_id,
                category_id=category_id,
                note=row.note,
                method="import",
            )
        )

    @staticmethod
    def _read(
        path: Path, mapping: CsvMapping, exponent: int
    ) -> tuple[list[tuple[int, _Row]], list[str]]:
        rows: list[tuple[int, _Row]] = []
        errors: list[str] = []
        with path.open(newline="", encoding=mapping.encoding) as handle:
            reader = csv.DictReader(handle, delimiter=mapping.delimiter)
            headers = reader.fieldnames or []
            wanted = [mapping.date_column, mapping.amount_column]
            missing = [c for c in wanted if c not in headers]
            if missing:
                raise ValidationError(f"CSV is missing column(s): {', '.join(missing)}")
            for record in reader:
                line_no = reader.line_num
                try:
                    day = datetime.strptime(
                        record[mapping.date_column].strip(), mapping.date_format
                    ).date()
                    amount = parse_decimal(record[mapping.amount_column], mapping.decimal_separator)
                    direction: Direction = mapping.default_direction
                    if mapping.signed_amount:
                        direction = "out" if amount < 0 else "in"
                    minor = to_minor(abs(amount), exponent)
                    rows.append(
                        (
                            line_no,
                            _Row(
                                day,
                                minor,
                                direction,
                                _cell(record, mapping.vendor_column),
                                _cell(record, mapping.category_column),
                                _cell(record, mapping.note_column),
                            ),
                        )
                    )
                except (ValueError, ValidationError, KeyError) as exc:
                    errors.append(f"line {line_no}: {exc}")
        return rows, errors


def _cell(record: dict[str, str], column: str | None) -> str | None:
    if column is None:
        return None
    value = (record.get(column) or "").strip()
    return value or None
