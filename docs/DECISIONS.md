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
`with uow` does BEGIN IMMEDIATE/COMMIT (see D-015); nested ones use SAVEPOINTs so a handled inner failure rolls back only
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
`core/` and `adapters/` depend only on the standard library and `python-dateutil`. Checked in a
clean virtualenv: installing the wheel pulls in exactly `python-dateutil` (pure Python, `py3-none-any`
wheel) and `tzdata` (a data-only package), and nothing else. No native extension anywhere. Flet is
confined to `apps/gui` and is an optional extra.

## D-011 Android feasibility spike (M6): provisional GO for Flet, not yet proven on a device
**What was not done:** no APK was built. The build machine has no Flutter SDK and no Android SDK,
and `flet build apk` needs both (several GB of downloads plus accepting Android's SDK licence).
That needs the owner's go-ahead, so this milestone is **not fully done**: the real-build check below
is outstanding.

**What was verified instead (all green):**
* The wheel ships `blokkol/migrations/*.sql`; a clean venv with only the wheel finds them and
  `blokkol init` creates and migrates a database (Q-002 for installed packages).
* The private-storage path works: `apps/gui/platform.py` reads `FLET_APP_STORAGE_DATA`, calls the
  `paths.py` override, and a database created there survives a "restart" (a second `open_services`).
  Covered by `tests/integration/test_packaging.py`.
* `core/` and `adapters/` import no platform code (layering tests) and add no native dependency (D-010).
* The GUI works at phone width (375 px) in a browser, and every screen drives through the `Host`
  protocol with no business logic in the views.

**Prepared, untested on a device:** `src/main.py` (entry for `flet build`), `[tool.flet]` in
`pyproject.toml`, and `scripts/sync_migrations.py` which copies the master migrations next to the
package because `flet build` packages `src/` only (the APK case flagged in AGENTS.md 15.2).

**Risks to check on the first real build (in order):**
1. The app starts at all (Flet's Python-on-Android runtime, `python-dateutil`/`tzdata` import).
2. `import sqlite3` works on the bundled CPython and its SQLite is new enough. We need 3.24+
   (`INSERT ... ON CONFLICT DO UPDATE` in `fx_rate`), `printf()` and recursive CTEs; WAL must be
   allowed in the app-private directory.
3. Migrations are found in the APK (run `scripts/sync_migrations.py` first).
4. A transaction added, the app killed, the app restarted: the data is still there.

**How to run it:** `python scripts/sync_migrations.py` then `flet build apk` (needs Java 17, the
Flutter SDK and the Android SDK; `flet build` can fetch Flutter itself).

**Decision rule:** if 1-4 pass, continue with Flet. If any fails and cannot be fixed inside
`apps/gui/` or by a small, concrete change, keep `core/`, `adapters/` and `schema/` untouched and
replace only `apps/gui/` (Kivy, or a Flutter/Dart UI reading the same SQLite schema). Do not refactor
`core/` for Android unless a concrete failure demands it.

## D-012 Flet 1.x notes (M5)
Learned the hard way against Flet 1.1.4; keep when touching the GUI:
* A control with `expand=True` must be a *direct* child of a Row or Column. Inside `Row(wrap=True)`
  (a Flutter `Wrap`) or inside a Container it renders as a blank/grey box with no console error.
  Use `ResponsiveRow` with `col={...}` for fields that must share a line and wrap on phones.
* Wrapping a screen in an extra `Container(width=..., alignment=...)` blanked the screen, so content
  simply fills the width.
* Controls cannot `update()` unless attached to a page, so views talk to a small `Host` protocol
  (`apps/gui/host.py`); tests pass a fake host and need no window.
* `python scripts/gui_web.py` serves the GUI over a demo database for development. Flet may try to
  `pip install` its web/CLI extras into whichever Python environment it finds, so install
  `pip install -e ".[dev]"` first.

## D-013 Editors save atomically (M5)
`TransactionService.save_items(txn_id, drafts, patch)` applies a transaction patch and replaces the
items in one unit of work (updates by id, adds, removes the rest) and refuses to over-allocate.
`add_transaction(..., require_exact=False)` lets an editor with a live reconcile indicator save a
partly allocated receipt, like incremental entry does. The pure arithmetic lives in
`core/domain/reconcile.py` and is shared by the services and the indicator.

## D-014 Unicode-aware name matching (final verification)
SQLite's `COLLATE NOCASE` and `LIKE` only fold ASCII, so "Əsas hesab" and "əsas hesab" were treated
as different names and `upsert_*` would have created duplicates (a real bug for Azerbaijani, Turkish
and German names, found by `test_robustness.py`). Every connection now registers a deterministic
`casefold()` SQL function; name lookups, text search and ordering compare `casefold()` values on both
sides (`ß` matches `ss`). No schema change.

## D-015 Writers queue instead of failing (final verification)
With a deferred `BEGIN`, a transaction that read and then wrote could fail instantly with
"database is locked" when another connection wrote in between, regardless of `busy_timeout`
(4 concurrent writers lost 3 of 4 in a test). The outermost unit of work now uses `BEGIN IMMEDIATE`,
so writers wait their turn up to `busy_timeout` (5 s); in WAL mode readers are not blocked.
