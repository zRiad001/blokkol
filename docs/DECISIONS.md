# Decision log

Short ADR-style entries, newest last.

## D-001 Tooling (M0)
Python 3.11+, `hatchling` build backend, `ruff` (lint + format), `pytest`, `mypy`. One command:
`python scripts/check.py` (or `make check`) runs ruff check, ruff format --check,
`mypy --strict` on `core/`, plain `mypy` on `adapters/`, `bootstrap.py` and `apps/`, then pytest.
`mypy --strict` cannot be set per package in config, hence two invocations.

## D-002 Layering is enforced by a test (M0)
`tests/architecture/test_layering.py` parses real imports with `ast`. `core/` may not import
`adapters`, `apps`, `bootstrap`, `flet`, `sqlite3`, `os`, `pathlib`, `shutil`, `subprocess`,
`socket`; `adapters/` may not import `apps`, `bootstrap`, `flet`, `subprocess`; `apps/` may not
import `sqlite3` or `adapters` and may contain no SQL strings. The checker has its own tests so a
broken checker cannot pass silently.

## D-003 Plain tables, not STRICT (M1)
See Q-009. Portability to older Android SQLite wins over type enforcement; `CHECK` constraints and
service validation cover the invariants.

## D-004 Re-entrant unit of work with SAVEPOINTs (M1)
Services call each other (recurrence generation calls `TransactionService`). The outermost
`with uow` does BEGIN/COMMIT; nested ones use SAVEPOINTs so a handled inner failure rolls back only
the inner writes. `sqlite3.IntegrityError` is translated to `ConstraintViolation`.

## D-005 Autocommit connection (M1)
Connections use `isolation_level=None` and the unit of work issues BEGIN/COMMIT itself, so
transaction boundaries are explicit and the migration runner can wrap a whole file plus its
`user_version` bump in one transaction.

## D-006 Number parsing is strict (M2)
`parse_decimal` accepts a thousands separator only in well-formed groups of three. `"2,0"` is an
error rather than silently becoming 20. Floats are refused outright for money.

## D-007 Rounding (M2)
All rounding lives in `core/domain/money.py`: round-half-up, ties away from zero for negatives.

## D-008 Recurrence template and idempotency (M4)
See Q-008. Generation skips a date when a transaction of the recurrence (soft-deleted included)
already sits on it, or when it is not later than the latest existing occurrence, so confirming an
occurrence and moving its date never makes the original date reappear.

## D-009 Report semantics (M4)
Only `posted` transactions count. No FX conversion in the MVP: every figure is per currency.
For `group_by=category`, items without a category inherit the transaction category at query time,
and the part of the amount items do not cover (adjustment, unallocated remainder) goes to the
transaction category. `cheapest_vendor_for` ranks vendors by their latest price per base unit.

## D-010 Dependencies checked for Android (M2/M4)
`core/` and `adapters/` depend only on the standard library and `python-dateutil` (pure Python,
no native extension, only `six` as a transitive dependency). Flet is confined to `apps/gui`.
