# AGENTS.md — Blokkol

Instructions for coding agents building **Blokkol**, a local-first personal finance tracker.
Read this whole file before writing code. Follow the milestones in order. When this file and your instincts disagree, this file wins; if something is genuinely ambiguous, record the question in `docs/QUESTIONS.md` and pick the simplest option that keeps the rules below intact.

---

## 1. Product goal

Track **all money movement in one place**, optionally down to **individual items**.

- Every transaction has: direction (in / out / transfer), payment method, date+time, amount, currency, vendor, category, optional "part of something" group, recurrence info, free-text note, tags.
- A transaction **may** be broken into items (e.g. a grocery receipt with 20 lines). Items are optional: a transaction without items is fully valid.
- Each item has: name, optional product link, type/category, quantity, unit, **normal (list) price**, **discount**, **price actually paid**, and derived **price per base unit** (e.g. price/kg, price/l) so the same product can be compared across vendors and over time.
- Runs on a **Linux desktop** first. **Android is a later target**, so every decision below is made to keep that door open.

### Non-goals for the MVP
Bank API integrations, multi-user, cloud sync, OCR of receipts, budgeting/forecasting, investment tracking, encryption at rest. Do not build these; do not add hooks that complicate the MVP for them. (The schema is already sync-friendly; that is enough.)

---

## 2. Technology decisions (fixed for the MVP)

| Concern | Decision | Why |
|---|---|---|
| Language | Python 3.11+ | Required by the project owner |
| Database | **SQLite** via stdlib `sqlite3` | Single file, works on Linux and Android, no server |
| Data access | Plain SQL in repository classes, **no ORM** | Portability, transparency, no native deps |
| Migrations | Hand-written `.sql` files + tiny runner using `PRAGMA user_version` | Language-neutral, reusable by a future non-Python client |
| Core deps | **Pure-Python only** (stdlib, `python-dateutil` for RRULE) | Native extensions complicate Android packaging |
| CLI | `argparse` (stdlib) | Zero extra deps |
| GUI | **Flet** (Python UI on Flutter) | Single Python codebase with a documented path to Android builds |
| Tests | `pytest` | |
| Lint/format/types | `ruff` (lint + format), `mypy --strict` on `core/` | |
| Packaging | `pyproject.toml`, `src/` layout, `uv` or `pip` | |

> Flet's Android support must be **verified in Milestone 6** with a real build before promising it. If it fails, the fallback is to keep `core/` and `schema/` untouched and replace only `apps/gui/` (e.g. Kivy, or a Flutter/Dart rewrite of the UI reading the same SQLite schema). This is why the architecture below is strict about layering.

---

## 3. Architecture and hard rules

Three layers. Dependencies point **inward only**.

```
apps/ (cli, gui)  ──►  core/services  ──►  core/domain
                            │
                            ▼
                      core/ports (Protocols)
                            ▲
                            │ implements
                     adapters/ (sqlite, importers)
```

**Rules (non-negotiable):**

1. `core/` must not import from `adapters/` or `apps/`, nor from `flet`, `sqlite3`, `os.path`-style platform code, or anything UI/IO related. It receives repositories through interfaces (`core/ports`).
2. `apps/*` must not contain SQL and must not touch `sqlite3`. They call **services only**.
3. All SQL lives in `adapters/storage_sqlite/`. Schema lives in `schema/migrations/`.
4. **No hard-coded paths.** The DB path, export dir, etc. come from a `Config` object injected at startup. Default path resolution lives in one function (`apps/common/paths.py`) so Android can override it later.
5. **No subprocess calls, no shell, no desktop-only libraries** in `core/` or `adapters/`.
6. **Money is integer minor units** (cents) plus an ISO-4217 currency code. Never `float` for money. Quantities are stored as integer thousandths (`quantity_milli`). `Decimal` is allowed in domain code for display math, never in storage.
7. **IDs are ULIDs/UUIDv7-style sortable strings** generated in Python (`core/ids.py`), never autoincrement ints.
8. **Timestamps** are stored as ISO-8601 UTC strings plus the original `tz_offset_min` integer.
9. Every mutable table has `created_at`, `updated_at`, `deleted_at` (soft delete). Queries exclude soft-deleted rows by default.
10. Every schema change is a **new numbered migration**. Never edit an applied migration.
11. Every behavior in `core/` has a unit test. Services are tested against a real temporary SQLite file (not mocks).

---

## 4. Repository layout

```
blokkol/
├── AGENTS.md
├── README.md
├── pyproject.toml
├── schema/
│   ├── migrations/
│   │   ├── 0001_init.sql
│   │   └── 0002_views.sql
│   └── README.md                 # human docs of the data model
├── src/blokkol/
│   ├── core/
│   │   ├── domain/               # dataclasses + pure functions
│   │   │   ├── money.py          # Money, minor-unit math, rounding
│   │   │   ├── units.py          # unit conversion, price-per-base-unit
│   │   │   ├── models.py         # Account, Transaction, Item, Vendor, ...
│   │   │   ├── recurrence.py     # RRULE expansion
│   │   │   └── errors.py         # domain exceptions
│   │   ├── ports.py              # Repository Protocols (interfaces)
│   │   ├── services/
│   │   │   ├── transactions.py   # add/edit/delete, reconcile items
│   │   │   ├── catalog.py        # vendors, categories, products, tags, groups
│   │   │   ├── recurrence.py     # generate scheduled -> posted
│   │   │   └── reports.py        # summaries, price history
│   │   └── ids.py
│   ├── adapters/
│   │   ├── storage_sqlite/
│   │   │   ├── db.py             # connect, PRAGMAs, migration runner
│   │   │   ├── repositories.py   # SQL implementations of ports
│   │   │   └── unit_of_work.py   # transaction boundary
│   │   └── importers/
│   │       └── csv_import.py
│   └── apps/
│       ├── common/
│       │   ├── config.py
│       │   └── paths.py
│       ├── cli/
│       │   └── main.py
│       └── gui/
│           └── main.py           # Flet app, thin
├── tests/
│   ├── unit/                     # core/domain, no DB
│   ├── integration/              # services + temp SQLite
│   ├── architecture/             # dependency-rule tests
│   └── fixtures/                 # sample CSVs, seed data
└── docs/
    ├── QUESTIONS.md
    └── DECISIONS.md              # short ADR-style log
```

Add `tests/architecture/test_layering.py`, which scans imports and fails if any rule in section 3 (1, 2) is violated.

---

## 5. Data model

Implement as `schema/migrations/0001_init.sql`. SQLite specifics: `PRAGMA foreign_keys = ON` on every connection; use `STRICT` tables where available (SQLite ≥ 3.37), otherwise plain tables with explicit `CHECK`s. Keep the SQL standard enough to port.

### 5.1 Conventions
- `id TEXT PRIMARY KEY` (ULID).
- Money columns end in `_minor`, are `INTEGER`, and are interpreted in the row's/parent's currency.
- Timestamps: `TEXT` ISO-8601 UTC, e.g. `2026-10-10T11:35:00Z`.

### 5.2 Tables

```sql
CREATE TABLE currency (
  code TEXT PRIMARY KEY,            -- 'EUR', 'USD'
  exponent INTEGER NOT NULL         -- 2 for EUR, 0 for JPY
);

CREATE TABLE account (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('cash','bank','card','wallet','other')),
  currency TEXT NOT NULL REFERENCES currency(code),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE vendor (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT,                        -- 'supermarket', 'online', 'person', ...
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE category (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  parent_id TEXT REFERENCES category(id),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE txn_group (            -- "part of something": trip, renovation, event
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE recurrence (
  id TEXT PRIMARY KEY,
  rrule TEXT NOT NULL,              -- RFC 5545 RRULE, e.g. 'FREQ=MONTHLY;BYMONTHDAY=1'
  starts_on TEXT NOT NULL,          -- date
  ends_on TEXT,                     -- date, nullable
  expected_amount_minor INTEGER,
  currency TEXT REFERENCES currency(code),
  label TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE unit (
  code TEXT PRIMARY KEY,            -- 'g','kg','ml','l','piece','pack'
  base_unit TEXT NOT NULL,          -- 'kg','l','piece'
  factor REAL NOT NULL              -- multiply quantity by factor to get base units
);                                  -- g->kg 0.001, kg->kg 1, ml->l 0.001, piece->piece 1

CREATE TABLE product (              -- optional: enables price comparison across receipts
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT,
  default_category_id TEXT REFERENCES category(id),
  base_unit TEXT NOT NULL,          -- must match unit.base_unit family
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE "transaction" (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES account(id),
  direction TEXT NOT NULL CHECK (direction IN ('in','out','transfer')),
  status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','scheduled')),
  occurred_at TEXT NOT NULL,        -- UTC
  tz_offset_min INTEGER NOT NULL DEFAULT 0,
  amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),   -- what actually moved
  currency TEXT NOT NULL REFERENCES currency(code),
  adjustment_minor INTEGER NOT NULL DEFAULT 0,  -- signed; checkout coupon (-), bag fee (+), rounding
  method TEXT,                      -- 'card','cash','transfer','direct_debit',...
  vendor_id TEXT REFERENCES vendor(id),
  category_id TEXT REFERENCES category(id),
  group_id TEXT REFERENCES txn_group(id),
  recurrence_id TEXT REFERENCES recurrence(id),
  transfer_account_id TEXT REFERENCES account(id),  -- required iff direction='transfer'
  note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
  CHECK ((direction = 'transfer') = (transfer_account_id IS NOT NULL))
);

CREATE TABLE item (
  id TEXT PRIMARY KEY,
  transaction_id TEXT NOT NULL REFERENCES "transaction"(id),
  position INTEGER NOT NULL DEFAULT 0,
  name TEXT NOT NULL,
  product_id TEXT REFERENCES product(id),
  category_id TEXT REFERENCES category(id),
  item_type TEXT,                   -- free label: 'food','household',...
  quantity_milli INTEGER NOT NULL DEFAULT 1000 CHECK (quantity_milli > 0),  -- 1.5 kg = 1500
  unit TEXT REFERENCES unit(code),
  list_price_minor INTEGER NOT NULL,   -- normal total for the line, before discount
  discount_minor INTEGER NOT NULL DEFAULT 0 CHECK (discount_minor >= 0),
  line_total_minor INTEGER NOT NULL,   -- what was actually paid for the line
  note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
  CHECK (line_total_minor = list_price_minor - discount_minor)
);

CREATE TABLE tag (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);
CREATE TABLE transaction_tag (
  transaction_id TEXT NOT NULL REFERENCES "transaction"(id),
  tag_id TEXT NOT NULL REFERENCES tag(id),
  PRIMARY KEY (transaction_id, tag_id)
);
CREATE TABLE item_tag (
  item_id TEXT NOT NULL REFERENCES item(id),
  tag_id TEXT NOT NULL REFERENCES tag(id),
  PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE fx_rate (
  on_date TEXT NOT NULL, from_ccy TEXT NOT NULL, to_ccy TEXT NOT NULL,
  rate REAL NOT NULL,
  PRIMARY KEY (on_date, from_ccy, to_ccy)
);

CREATE TABLE attachment (            -- receipt photos etc.; store a relative path, not a blob
  id TEXT PRIMARY KEY,
  transaction_id TEXT NOT NULL REFERENCES "transaction"(id),
  rel_path TEXT NOT NULL,
  kind TEXT,
  created_at TEXT NOT NULL, deleted_at TEXT
);

CREATE INDEX idx_txn_date ON "transaction"(occurred_at);
CREATE INDEX idx_txn_vendor ON "transaction"(vendor_id);
CREATE INDEX idx_txn_category ON "transaction"(category_id);
CREATE INDEX idx_txn_group ON "transaction"(group_id);
CREATE INDEX idx_item_txn ON item(transaction_id);
CREATE INDEX idx_item_product ON item(product_id);
```

Seed in the same or a following migration: common currencies (EUR, USD, GBP, CHF, JPY) and units (g, kg, ml, l, piece, pack).

### 5.3 Views (`0002_views.sql`)

```sql
-- Price paid per base unit (e.g. EUR per kg), only for items with a unit
CREATE VIEW v_item_unit_price AS
SELECT
  i.id AS item_id, i.transaction_id, i.product_id, t.vendor_id, t.occurred_at,
  i.line_total_minor, i.list_price_minor,
  u.base_unit,
  (i.quantity_milli / 1000.0) * u.factor AS base_quantity,
  i.line_total_minor / ((i.quantity_milli / 1000.0) * u.factor) AS paid_minor_per_base_unit,
  i.list_price_minor / ((i.quantity_milli / 1000.0) * u.factor) AS list_minor_per_base_unit
FROM item i
JOIN "transaction" t ON t.id = i.transaction_id
JOIN unit u ON u.code = i.unit
WHERE i.deleted_at IS NULL AND t.deleted_at IS NULL;
```

Floating point is acceptable **only** in derived views and display, never in stored amounts.

---

## 6. Domain rules and invariants (enforce in services, test each)

1. **Items are optional.** Zero items is valid.
2. **Reconciliation:** if a transaction has items, then `sum(item.line_total_minor) + adjustment_minor == amount_minor`. Services reject writes that violate this with `ReconciliationError`, and expose `reconcile_report(txn_id)` returning the difference. Provide a helper `add_unallocated_item(txn_id)` that creates a plain "Other / unallocated" item for the remainder.
3. **Currency:** an item inherits the transaction currency. No per-item currency.
4. **Transfers:** `direction='transfer'` requires `transfer_account_id != account_id`; transfers are excluded from income/spending totals by default.
5. **Discounts:** `list_price_minor >= discount_minor`; `line_total_minor` is always derived by the service, never trusted from the caller.
6. **Units:** if `unit` is set, it must exist; if `product_id` is set, the unit's `base_unit` must match the product's `base_unit`, otherwise `UnitMismatchError`.
7. **Recurrence:** a recurrence generates `status='scheduled'` transactions on demand (`generate_scheduled(until_date)`); confirming one sets `status='posted'` and allows editing amount/date. Generation must be **idempotent** (running twice creates no duplicates; key on `(recurrence_id, occurred date)`).
8. **Soft delete:** deleting a transaction also soft-deletes its items; restoring is out of scope for the MVP.
9. **Rounding:** all rounding goes through `core/domain/money.py` (banker's rounding is *not* used; use round-half-up on minor units) and has tests.
10. **Defaults:** if an item has no category, it inherits the transaction's category in reports (resolve at query time, do not copy).

---

## 7. Service API (core/services)

Signatures are guidance; keep names stable once tests exist. All services take repositories via constructor injection and a unit-of-work for transactional writes.

```
TransactionService
  add_transaction(NewTransaction, items: list[NewItem] = []) -> Transaction
  update_transaction(id, patch) -> Transaction
  delete_transaction(id) -> None
  add_item(txn_id, NewItem) -> Item
  update_item(item_id, patch) -> Item
  remove_item(item_id) -> None
  reconcile_report(txn_id) -> ReconcileReport
  add_unallocated_item(txn_id) -> Item
  get(id) -> TransactionWithItems
  search(filters: TxnFilter, limit, offset) -> list[Transaction]

CatalogService
  upsert_vendor / upsert_category / upsert_product / upsert_group / upsert_tag
  list_* (with optional text filter, for autocomplete)

RecurrenceService
  create_recurrence(...)
  generate_scheduled(until: date) -> list[Transaction]
  confirm_scheduled(txn_id, overrides) -> Transaction

ReportService
  summary(period, group_by: 'category'|'vendor'|'group'|'month', include_transfers=False)
  product_price_history(product_id) -> list[PricePoint]      # uses v_item_unit_price
  cheapest_vendor_for(product_id, since: date) -> list[VendorPrice]
  spending_in_group(group_id) -> GroupSummary
```

`TxnFilter` supports: date range, direction, account, vendor, category (including descendants), group, tag, amount range, text search on note/item names, status.

---

## 8. CLI (first user interface)

Entry point `blokkol` (console script). Commands must be thin wrappers over services and support `--db PATH` (default from `paths.py`) and `--json` for machine-readable output.

```
blokkol init                               # create DB, run migrations
blokkol account add NAME --kind bank --currency EUR
blokkol add --account A --out 23.40 --vendor "Lidl" --category Groceries \
               --method card --at "2026-10-10 12:30" [--group G] [--tag T ...]
blokkol item add TXN_ID --name "Milk 1L" --qty 2 --unit l --list 1.20 --discount 0.20
blokkol show TXN_ID
blokkol list [filters...]
blokkol reconcile TXN_ID [--fix-unallocated]
blokkol recurring add --rrule "FREQ=MONTHLY;BYMONTHDAY=1" --out 650 --label Rent ...
blokkol recurring generate --until 2026-12-31
blokkol report summary --by category --month 2026-10
blokkol report price PRODUCT        # price/kg history and cheapest vendor
blokkol import csv FILE --mapping mapping.toml
```

Amounts on the command line are entered in major units (`23.40`) and converted to minor units at the boundary using the currency exponent.

---

## 9. GUI (Milestone 5+)

Flet app in `apps/gui/`. Rules:
- Views contain **no business logic**; they call services and render results.
- Screens: Transactions list (filter bar), Add/Edit transaction (with an inline items editor and a live reconcile indicator), Reports (summary + product price history), Catalog management (vendors, categories, products, groups).
- Layout must be responsive (works at phone width) so the same screens survive on Android.
- All user-visible strings go through a single `strings.py` module (prepares for localization).
- No file dialogs or OS integration outside a small `apps/gui/platform.py` wrapper.

---

## 10. Milestones and acceptance criteria

Complete one milestone fully (code + tests + docs) before starting the next. After each, update `README.md` and append to `docs/DECISIONS.md` if you made a non-obvious choice.

### M0 — Skeleton
- `pyproject.toml`, `src/` layout, `ruff`, `mypy`, `pytest` configured and passing on an empty suite.
- `tests/architecture/test_layering.py` in place.
- **Done when:** `pytest`, `ruff check`, `mypy` all pass in CI/locally with one command (`make check` or documented script).

### M1 — Schema and storage
- Migrations `0001`, `0002` plus seeds; migration runner using `PRAGMA user_version`; `connect()` enables foreign keys and WAL.
- Repositories for all tables; unit of work.
- **Done when:** a test creates a fresh DB, applies migrations, inserts one of everything, and reads it back; re-running migrations is a no-op; CHECK constraints are proven by tests that expect `IntegrityError`.

### M2 — Domain and services
- `money.py`, `units.py`, models, errors, ULID generation.
- `TransactionService`, `CatalogService` with all invariants from section 6 (1–6, 8–10).
- **Done when:** integration tests cover reconciliation success and failure, discount math, unit mismatch, transfer rules, soft delete cascade, and the `v_item_unit_price` view (e.g. 1500 g at €3.00 → €2.00/kg).

### M3 — CLI MVP
- Commands `init`, `account add`, `add`, `item add`, `show`, `list`, `reconcile`.
- **Done when:** a scripted end-to-end test enters a 5-item grocery receipt with one discounted item and one checkout coupon, and `reconcile` reports zero difference.

### M4 — Recurrence, reports, import
- `RecurrenceService` (idempotent generation), `ReportService`, CSV importer with mapping file, report commands.
- **Done when:** generating twice yields no duplicates; `report price` returns correct per-kg history across two vendors; importing a sample CSV from `tests/fixtures/` produces the expected transactions and is safe to re-run (dedupe on a stable hash of date+amount+vendor+account).

### M5 — Desktop GUI (Flet)
- Screens from section 9, running on Linux.
- **Done when:** a user can add a transaction with items, see the reconcile indicator turn green, and view a monthly summary, all without the CLI.

### M6 — Android feasibility spike
- Attempt `flet build apk` (or the current documented Flet Android build flow). Verify: app starts, creates its DB in the app-private directory via `paths.py` override, adds a transaction, restarts and still shows it.
- Write findings to `docs/DECISIONS.md`: what worked, what broke, and the recommended path (continue with Flet, or swap `apps/gui/` while keeping `core/`, `adapters/`, `schema/`).
- **Done when:** a clear go/no-go decision is documented. Do not refactor `core/` for Android unless a concrete failure demands it.

---

## 11. Testing standards

- `tests/unit/`: pure functions (money, units, recurrence expansion). No DB.
- `tests/integration/`: services against a temp SQLite file created per test (use `tmp_path`).
- `tests/architecture/`: import-rule enforcement.
- Use factory helpers in `tests/factories.py` to build accounts/transactions/items in one line.
- Money tests must include: 0-exponent currency (JPY), half-up rounding edge cases, and large amounts.
- Never mark a task done with failing or skipped tests.

---

## 12. Code conventions

- Type hints everywhere; `mypy --strict` clean for `core/`.
- Domain models are frozen dataclasses; mutation happens by creating new objects through services.
- Raise domain exceptions from `core/domain/errors.py`; adapters translate DB errors into domain errors (e.g. `IntegrityError` → `ConstraintViolation`).
- Functions small and single-purpose; no business logic in repositories (they only persist and query).
- SQL: parameterized queries only, never string-formatted values. One SQL statement per constant or clearly named method.
- Docstrings on all public services explaining invariants, not restating the signature.
- Commits: small and conventional (`feat:`, `fix:`, `test:`, `docs:`, `refactor:`), one logical change each.

---

## 13. Working agreement for agents

1. Start each task by stating which milestone and which numbered rule(s) it touches.
2. Do not add features, tables, or dependencies not listed here. If you believe one is needed, add it to `docs/QUESTIONS.md` with the reason and continue with the simplest compliant approach.
3. Do not add a dependency to `core/` or `adapters/` without checking it is pure Python and installable on Android; record the check in `docs/DECISIONS.md`.
4. Keep `schema/README.md` in sync with migrations (table purposes and invariants).
5. Never weaken a test to make it pass; fix the code or raise a question.
6. Before finishing a milestone, run the full check (lint, types, tests), confirm every "Done when" item, and summarize what was built and what was deliberately left out.
7. Prefer deleting complexity to adding it. This is an MVP: correct data model first, polish later.

---

## 14. Glossary

- **Minor units:** smallest currency subdivision (cents). €23.40 = `2340`, with `exponent = 2`.
- **List price:** the normal, undiscounted price of an item line.
- **Line total:** what was actually paid for the line (`list − discount`).
- **Adjustment:** transaction-level signed correction not attributable to items (checkout coupon, bag fee, rounding).
- **Group:** a project/event a transaction belongs to ("part of something"), independent of category.
- **Base unit:** the normalized unit used for price comparison (kg, l, piece).

---

## 15. Resolved questions (owner decisions)

Added after M1. These amend the sections above where they differ; details and rationale are in
`docs/QUESTIONS.md` and `docs/DECISIONS.md`.

1. **Composition root (Q-001, decided 2026-10-12).** A small module `blokkol/bootstrap.py` builds the
   services from a database path. `apps/*` must **not** import `blokkol.adapters`; they import
   `blokkol.bootstrap` and `blokkol.core` only, which makes rule 2 literally true. `core/` and
   `adapters/` must not import `blokkol.bootstrap`.
2. **Migrations in the package (Q-002).** `schema/migrations/` stays at the repo root as the single
   master copy. The build config copies it into the package as `blokkol/migrations/`; the app finds
   its migrations inside its own package (and in a source checkout). Re-verify the APK case in M6.
3. **Attachments are immutable (Q-003).** No `updated_at` on `attachment`: add, then soft-delete.
   Adding the column later is a one-line migration if that ever changes.
4. **Transfer and discount checks are service-only (Q-004).** No database `CHECK` for
   `transfer_account_id != account_id` or `list_price_minor >= discount_minor`; M2 tests cover both.
5. **Type checking (Q-005).** `mypy --strict` stays on `core/`. Plain (non-strict) `mypy` also runs
   over `adapters/` and `bootstrap`, so storage code is checked against the ports; the runtime
   conformance test stays as a second safety net.
6. **Reconciliation on incremental writes (Q-006, decided 2026-11-08).** `add_transaction` with items
   must reconcile exactly. `add_item`, `update_item` and `update_transaction` may leave a transaction
   under-allocated (transient) but must raise `ReconciliationError` if items + adjustment exceed the
   amount. `reconcile_report` shows the difference; `add_unallocated_item` closes it.
7. **Accounts live in `CatalogService` (Q-007, decided 2026-11-08).** `add_account(name, kind,
   currency)` validates the currency; `list_accounts(include_deleted=False)` lists them. No separate
   AccountService.
