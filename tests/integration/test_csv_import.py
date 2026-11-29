"""M4: CSV importer (mapping file, safe to re-run)."""

from __future__ import annotations

from pathlib import Path

import pytest

from blokkol.bootstrap import Services
from blokkol.core.domain.errors import NotFoundError, ValidationError
from blokkol.core.domain.models import TxnFilter

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CSV = FIXTURES / "bank_statement.csv"
MAPPING = FIXTURES / "bank_mapping.toml"


@pytest.fixture
def bank(svc: Services) -> Services:
    svc.catalog.add_account("Checking", "bank", "EUR")
    return svc


def test_import_creates_the_expected_transactions(bank: Services) -> None:
    result = bank.import_csv(CSV, MAPPING)
    assert (result.imported, result.skipped_duplicates) == (6, 0)
    assert len(result.errors) == 1 and "line 7" in result.errors[0]  # the broken date row

    by_note = {t.note: t for t in bank.transactions.search(limit=None)}
    salary = by_note["October salary"]
    assert (salary.direction, salary.amount_minor) == ("in", 250000)
    assert salary.occurred_at == "2026-10-01T00:00:00Z"
    rent = by_note["October rent"]
    assert (rent.direction, rent.amount_minor) == ("out", 65000)

    lidl = bank.catalog.find_vendor("Lidl")
    assert sorted(
        t.amount_minor for t in bank.transactions.search(TxnFilter(vendor_id=lidl.id), limit=None)
    ) == [1210, 2340]
    assert {c.name for c in bank.catalog.list_categories()} == {
        "Salary",
        "Groceries",
        "Eating out",
        "Rent",
    }


def test_two_identical_purchases_on_one_day_both_import(bank: Services) -> None:
    bank.import_csv(CSV, MAPPING)
    coffees = bank.transactions.search(
        TxnFilter(vendor_id=bank.catalog.find_vendor("Coffee Corner").id)
    )
    assert len(coffees) == 2


def test_rerunning_the_import_is_safe(bank: Services) -> None:
    bank.import_csv(CSV, MAPPING)
    again = bank.import_csv(CSV, MAPPING)
    assert (again.imported, again.skipped_duplicates) == (0, 6)
    assert len(bank.transactions.search(limit=None)) == 6


def test_a_longer_file_imports_only_the_new_rows(bank: Services, tmp_path: Path) -> None:
    bank.import_csv(CSV, MAPPING)
    longer = tmp_path / "next.csv"
    longer.write_text(
        CSV.read_text(encoding="utf-8")
        + "2026-10-02;Coffee Corner;Eating out;-3,50;third coffee\n"  # a genuine third coffee
        + "2026-10-20;Aldi;Groceries;-8,00;\n",
        encoding="utf-8",
    )
    result = bank.import_csv(longer, MAPPING)
    assert (result.imported, result.skipped_duplicates) == (2, 6)
    assert len(bank.transactions.search(limit=None)) == 8


def test_manual_entries_count_as_already_present(bank: Services) -> None:
    from datetime import UTC, datetime

    from blokkol.core.domain.models import NewTransaction

    acc = bank.catalog.find_account("Checking")
    lidl = bank.catalog.upsert_vendor("lidl")  # same vendor, different case
    bank.transactions.add_transaction(
        NewTransaction(
            acc.id, "out", 2340, datetime(2026, 10, 2, 17, 45, tzinfo=UTC), vendor_id=lidl.id
        )
    )
    result = bank.import_csv(CSV, MAPPING)
    assert result.imported == 5 and result.skipped_duplicates == 1


def _mapping(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "m.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_unsigned_amounts_use_the_default_direction(bank: Services, tmp_path: Path) -> None:
    csv_file = tmp_path / "plain.csv"
    csv_file.write_text('day,sum\n03/10/2026,"1,234.50"\n', encoding="utf-8")
    mapping = _mapping(
        tmp_path,
        '[file]\ndate_format = "%d/%m/%Y"\n[defaults]\naccount = "Checking"\ndirection = "in"\n'
        '[columns]\ndate = "day"\namount = "sum"\n',
    )
    result = bank.import_csv(csv_file, mapping)
    assert result.imported == 1
    (txn,) = bank.transactions.search(limit=None)
    assert (txn.direction, txn.amount_minor, txn.occurred_at[:10]) == ("in", 123450, "2026-10-03")


def test_bad_mapping_files_are_rejected(bank: Services, tmp_path: Path) -> None:
    with pytest.raises(ValidationError):
        bank.import_csv(CSV, _mapping(tmp_path, '[defaults]\naccount = "Checking"\n'))
    with pytest.raises(ValidationError):
        bank.import_csv(CSV, _mapping(tmp_path, '[columns]\ndate = "Date"\namount = "Amount"\n'))
    with pytest.raises(ValidationError):  # a column the file does not have
        bank.import_csv(
            CSV,
            _mapping(
                tmp_path,
                '[file]\ndelimiter = ";"\n[defaults]\naccount = "Checking"\n'
                '[columns]\ndate = "Date"\namount = "Nope"\n',
            ),
        )
    with pytest.raises(NotFoundError):
        bank.import_csv(
            CSV,
            _mapping(
                tmp_path,
                '[defaults]\naccount = "Ghost"\n[columns]\ndate = "Date"\namount = "Amount"\n',
            ),
        )
