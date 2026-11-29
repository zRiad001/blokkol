-- 0001_init: core tables, indexes, seed data.
-- Plain tables with explicit CHECKs (not STRICT) so the file also loads on the
-- older SQLite builds that ship with some Android Python distributions.
-- Money columns end in _minor (integer minor units). Timestamps are ISO-8601 UTC text.

CREATE TABLE currency (
  code TEXT PRIMARY KEY,
  exponent INTEGER NOT NULL CHECK (exponent BETWEEN 0 AND 4)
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
  kind TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE category (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  parent_id TEXT REFERENCES category(id),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE txn_group (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  kind TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE recurrence (
  id TEXT PRIMARY KEY,
  rrule TEXT NOT NULL,
  starts_on TEXT NOT NULL,
  ends_on TEXT,
  expected_amount_minor INTEGER,
  currency TEXT REFERENCES currency(code),
  label TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE unit (
  code TEXT PRIMARY KEY,
  base_unit TEXT NOT NULL,
  factor REAL NOT NULL CHECK (factor > 0)
);

CREATE TABLE product (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  brand TEXT,
  default_category_id TEXT REFERENCES category(id),
  base_unit TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT
);

CREATE TABLE "transaction" (
  id TEXT PRIMARY KEY,
  account_id TEXT NOT NULL REFERENCES account(id),
  direction TEXT NOT NULL CHECK (direction IN ('in','out','transfer')),
  status TEXT NOT NULL DEFAULT 'posted' CHECK (status IN ('posted','scheduled')),
  occurred_at TEXT NOT NULL,
  tz_offset_min INTEGER NOT NULL DEFAULT 0,
  amount_minor INTEGER NOT NULL CHECK (amount_minor >= 0),
  currency TEXT NOT NULL REFERENCES currency(code),
  adjustment_minor INTEGER NOT NULL DEFAULT 0,
  method TEXT,
  vendor_id TEXT REFERENCES vendor(id),
  category_id TEXT REFERENCES category(id),
  group_id TEXT REFERENCES txn_group(id),
  recurrence_id TEXT REFERENCES recurrence(id),
  transfer_account_id TEXT REFERENCES account(id),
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
  item_type TEXT,
  quantity_milli INTEGER NOT NULL DEFAULT 1000 CHECK (quantity_milli > 0),
  unit TEXT REFERENCES unit(code),
  list_price_minor INTEGER NOT NULL,
  discount_minor INTEGER NOT NULL DEFAULT 0 CHECK (discount_minor >= 0),
  line_total_minor INTEGER NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT,
  CHECK (line_total_minor = list_price_minor - discount_minor)
);

CREATE TABLE tag (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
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
  rate REAL NOT NULL CHECK (rate > 0),
  PRIMARY KEY (on_date, from_ccy, to_ccy)
);

-- Attachments are immutable (add, then soft-delete): no updated_at (AGENTS.md 15.3).
CREATE TABLE attachment (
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
CREATE INDEX idx_txn_recurrence ON "transaction"(recurrence_id);
CREATE INDEX idx_item_txn ON item(transaction_id);
CREATE INDEX idx_item_product ON item(product_id);

-- Seed data ---------------------------------------------------------------
INSERT INTO currency (code, exponent) VALUES
  ('EUR', 2), ('USD', 2), ('GBP', 2), ('CHF', 2), ('JPY', 0);

-- factor: multiply a quantity in `code` by factor to get base units.
INSERT INTO unit (code, base_unit, factor) VALUES
  ('g',     'kg',    0.001),
  ('kg',    'kg',    1),
  ('ml',    'l',     0.001),
  ('l',     'l',     1),
  ('piece', 'piece', 1),
  ('pack',  'pack',  1);
