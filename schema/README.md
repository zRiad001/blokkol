# Blokkol data model

SQLite, one file. Migrations live in `schema/migrations/` and are applied in order by a
tiny runner that records the version in `PRAGMA user_version`. **Never edit an applied
migration; add a new numbered file.** The runner is language-neutral on purpose: another
client (for example a Dart UI) can read and migrate the same file.

Conventions

* `id` is a 26-character ULID (sortable, generated in Python, never autoincrement).
* Money columns end in `_minor`: integer minor units (cents) in the row's/parent's
  currency. Quantities are integer thousandths (`quantity_milli`: 1.5 kg = `1500`).
* Timestamps are ISO-8601 UTC text (`2026-10-10T11:35:00Z`). A transaction also keeps the
  original `tz_offset_min` so the local wall-clock time can be rebuilt.
* Every mutable table has `created_at`, `updated_at`, `deleted_at` (soft delete). Queries
  exclude soft-deleted rows by default. `attachment` is immutable: no `updated_at`.
* `PRAGMA foreign_keys = ON` and WAL are set on every connection.
* Floating point appears only in `unit.factor`, `fx_rate.rate` and the derived view.

## Tables

| Table | Purpose and invariants |
|---|---|
| `currency` | ISO-4217 code and minor-unit `exponent` (EUR 2, JPY 0). Seeded: EUR, USD, GBP, CHF, JPY. |
| `account` | Where money sits: `cash`, `bank`, `card`, `wallet`, `other`. Has a currency. |
| `vendor` | Who was paid / who paid you. Optional `kind`. |
| `category` | Self-referencing tree via `parent_id`. |
| `txn_group` | "Part of something": trip, renovation, event. Independent of category. |
| `recurrence` | Schedule only: RFC 5545 `rrule`, start/end date, expected amount. The template (account, vendor, ...) is the recurrence's earliest transaction; see `docs/DECISIONS.md`. |
| `unit` | `factor` converts a quantity in `code` to its `base_unit` (g to kg = 0.001). Seeded: g, kg, ml, l, piece, pack. |
| `product` | Optional catalogue entry enabling price comparison; `base_unit` must match items' unit family. |
| `transaction` | One money movement. `direction` is `in`/`out`/`transfer`; `CHECK`: a transfer has a destination account and only a transfer does. `amount_minor` is what actually moved (>= 0). `adjustment_minor` is a signed transaction-level correction (checkout coupon -, bag fee +, rounding). `status` is `posted` or `scheduled`. |
| `item` | Optional line of a transaction. `CHECK line_total = list_price - discount`; quantity > 0. Inherits the transaction currency. |
| `tag`, `transaction_tag`, `item_tag` | Free-form labels; tag names are unique. |
| `fx_rate` | Stored for later; no conversion happens in the MVP. |
| `attachment` | Receipt photos etc.: a relative path, never a blob. |

## Rules the database cannot express (enforced and tested in services)

* If a transaction has items: `sum(item.line_total) + adjustment == amount`. Adding items one at a time may leave it under-allocated, never over-allocated.
* `transfer_account_id != account_id`; `list_price >= discount`.
* If an item has a product and a unit, the unit's `base_unit` equals the product's.
* Deleting a transaction soft-deletes its items.
* Recurrence generation is idempotent.
* Items without a category inherit the transaction's category **at query time** (never copied).

## Views

`v_item_unit_price` (migration 0002): for items that have a unit, the price actually paid
and the list price per base unit (minor units per kg / l / piece), plus the currency.
1500 g paid 3.00 EUR gives `200.0` minor units per kg.
