# Blokkol

**Track all your money in one place, down to the individual item on a receipt.**

Blokkol is a local-first personal finance tracker. Every transaction can optionally be broken
into items, so you can answer questions like *"what did a kilo of flour cost me at Lidl versus
Aldi over the last year?"* instead of only *"how much did I spend on groceries?"*.

* **Local-first.** One SQLite file on your machine. No account, no server, no cloud.
* **Items are optional.** A transaction without items is fully valid. Add receipt lines only when you care.
* **Items reconcile.** `sum(item totals) + adjustment = amount`, and the app tells you when it does not
  (a checkout coupon or bag fee is a signed *adjustment*, not a fake item).
* **Prices you can compare.** Each item keeps list price, discount and price paid, plus a derived
  price per base unit (per kg, per litre, per piece) across vendors and time.
* **Money is exact.** Integer minor units plus a currency code. No floats for money, ever.
* **CLI and GUI.** A scriptable `blokkol` command (with `--json`) and a Flet app that works at phone width.

| Transactions | Add, with live reconcile indicator | Monthly summary |
|---|---|---|
| ![Transactions](docs/screenshots/transactions.jpg) | ![Reconcile](docs/screenshots/reconcile.jpg) | ![Summary](docs/screenshots/summary.jpg) |

## Status

| Milestone | State |
|---|---|
| M0 skeleton, M1 schema and storage, M2 domain and services | done |
| M3 CLI, M4 recurrence, reports, CSV import | done |
| M5 desktop GUI (Flet) | done, tested headlessly and checked in a browser at desktop and phone width |
| M6 Android feasibility | groundwork done; **a real `flet build apk` has not been run yet**, see [docs/DECISIONS.md](docs/DECISIONS.md) (D-011) |

Not in scope for the MVP: bank integrations, multi-user, cloud sync, receipt OCR, budgeting,
investments, encryption at rest.

## Install

Requires Python 3.11 or newer.

```powershell
git clone https://github.com/zRiad001/blokkol.git
cd blokkol
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -e ".[gui]"         # drop [gui] for the CLI only
```

The database lives in your platform's data directory (`~/.local/share/blokkol/blokkol.db` on Linux,
`%APPDATA%\blokkol\blokkol.db` on Windows). Override with `--db PATH`, `BLOKKOL_DB` or `BLOKKOL_HOME`.

## Command line

```text
blokkol init
blokkol account add Main --kind bank --currency EUR

# a 15.80 EUR receipt that included a 1.00 checkout coupon
blokkol add --account Main --out 15.80 --adjustment -1.00 --vendor Lidl \
            --category Groceries --method card --at "2026-10-10 12:30"
blokkol item add TXN_ID --name "Milk 1L" --qty 2 --unit l --list 1.20 --discount 0.20 --product Milk
blokkol item add TXN_ID --name Bread --list 2.50
blokkol reconcile TXN_ID                    # difference 0.00 EUR (reconciled)
blokkol reconcile TXN_ID --fix-unallocated  # adds an "Other / unallocated" item for the rest
blokkol show TXN_ID
blokkol list --month 2026-10 --vendor Lidl

blokkol recurring add --rrule "FREQ=MONTHLY;BYMONTHDAY=1" --account Main --out 650 --label Rent
blokkol recurring generate --until 2026-12-31      # idempotent: run it twice, no duplicates

blokkol report summary --by category --month 2026-10
blokkol report price Flour                         # price per kg history and cheapest vendor
blokkol import csv statement.csv --mapping mapping.toml
```

Amounts are typed in major units (`23.40`) and converted using the currency's exponent (`JPY` has none).
Add `--json` to any command for machine-readable output. `blokkol --help` lists everything.

### CSV import

A TOML mapping describes your bank's file (see [tests/fixtures](tests/fixtures)):

```toml
[file]
delimiter = ";"
date_format = "%Y-%m-%d"
decimal_separator = ","

[defaults]
account = "Checking"

[options]
signed_amount = true          # negative = money out

[columns]
date = "Date"
amount = "Amount"
vendor = "Payee"
category = "Category"
note = "Memo"
```

Re-running an import is safe: rows already present are skipped (two genuinely identical purchases on
one day are both kept, and neither is duplicated on the next run).

## Desktop app

```powershell
blokkol-gui
```

Screens: Transactions (search and filters), Add/Edit (inline items editor with a live reconcile
indicator), Reports (monthly summary, product price history), Catalog (accounts, vendors, categories,
products, groups). For development, `python scripts/gui_web.py` serves the same app in a browser over a
demo database.

## How it is built

Three layers; dependencies point inward only, and a test enforces it
([tests/architecture](tests/architecture/test_layering.py)).

```
apps/ (cli, gui)  ->  core/services  ->  core/domain
                           |
                      core/ports (Protocols)
                           ^
                           | implements
                   adapters/ (sqlite, csv importer)
```

* `core/` is pure Python: no SQL, no UI, no filesystem. Domain models are frozen dataclasses.
* `adapters/storage_sqlite/` holds all SQL, hand-written migrations in [schema/migrations](schema/migrations)
  (applied with `PRAGMA user_version`) and a re-entrant unit of work. No ORM.
* `apps/*` call services only. `blokkol/bootstrap.py` is the composition root.
* Pure-Python dependencies only in `core/` and `adapters/` (just `python-dateutil`), to keep Android open.
* IDs are sortable ULIDs, timestamps are UTC with the original offset, every table soft-deletes.

The data model and its invariants are documented in [schema/README.md](schema/README.md);
design choices in [docs/DECISIONS.md](docs/DECISIONS.md) and open questions in
[docs/QUESTIONS.md](docs/QUESTIONS.md). [AGENTS.md](AGENTS.md) is the full project specification.

## Development

```powershell
pip install -e ".[dev]"
python scripts/check.py        # ruff, ruff format, mypy --strict (core), mypy, pytest
```

Services are tested against a real temporary SQLite file, never mocks. Contributions are welcome:
open an issue first for anything that changes the schema, and add a new numbered migration instead
of editing an applied one.

## License

[MIT](LICENSE)
