# Open and resolved questions

Format: question, why it came up, what was chosen. Resolved items are mirrored in
`AGENTS.md` section 15.

## Resolved

* **Q-001 Composition root.** Who builds the services without `apps/` importing `adapters/`?
  Decided 2026-10-12: `blokkol/bootstrap.py`. Apps import `blokkol.bootstrap` and
  `blokkol.core` only.
* **Q-002 Migrations inside the package.** `schema/migrations/` is the single master copy; the
  wheel build copies it to `blokkol/migrations/`; a source checkout falls back to the repo path.
* **Q-003 Attachments immutable.** No `updated_at`; add then soft-delete.
* **Q-004 Transfer and discount checks.** Service-only, not database `CHECK`s.
* **Q-005 Type checking scope.** `mypy --strict` on `core/`, plain `mypy` on adapters, bootstrap
  and apps.
* **Q-006 Reconciliation on incremental writes.** `add_transaction` with items must reconcile
  exactly; `add_item`/`update_item`/`update_transaction` may under-allocate but never over-allocate.
* **Q-007 Accounts live in `CatalogService`.**

## Added during the build

* **Q-008 Recurrence has no account/vendor/category columns.** The `recurrence` table in the spec
  only stores the schedule, yet generated transactions need an account, direction and so on.
  *Chosen:* the earliest-created transaction carrying the recurrence id is the template;
  `create_recurrence` creates it as the first scheduled occurrence. *Alternative:* a migration
  adding template columns to `recurrence`. Revisit if templates need to outlive their first
  transaction being edited.
* **Q-009 STRICT tables.** The spec says "STRICT where available". A migration file cannot be
  conditional, and some Android Python builds ship older SQLite. *Chosen:* plain tables with
  explicit `CHECK`s everywhere. Revisit after the M6 spike once the Android SQLite version is known.
* **Q-010 `currency` in `v_item_unit_price`.** The spec view has no currency, so price points could
  not be kept apart per currency. *Chosen:* add `t.currency` to the view (additive).
* **Q-011 `pack` base unit.** The spec seeds `pack` but lists only kg/l/piece as base units.
  *Chosen:* `pack` is its own family (`base_unit = 'pack'`) so a pack is never compared to a piece.
* **Q-012 CSV dedupe key.** The spec says a hash of date+amount+vendor+account, but there is no
  column to store it. *Chosen:* compute the key on the fly and compare against existing rows by
  count (so two real identical purchases on one day both import once and stay idempotent on
  re-run). Direction is part of the key.
