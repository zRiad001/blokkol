-- 0002_views: derived price-per-base-unit view.
-- Floating point is acceptable ONLY here and in display code, never in stored amounts.
-- `currency` is exposed so price points are never compared across currencies by accident.
CREATE VIEW v_item_unit_price AS
SELECT
  i.id AS item_id, i.transaction_id, i.product_id, t.vendor_id, t.occurred_at, t.currency,
  i.line_total_minor, i.list_price_minor,
  u.base_unit,
  (i.quantity_milli / 1000.0) * u.factor AS base_quantity,
  i.line_total_minor / ((i.quantity_milli / 1000.0) * u.factor) AS paid_minor_per_base_unit,
  i.list_price_minor / ((i.quantity_milli / 1000.0) * u.factor) AS list_minor_per_base_unit
FROM item i
JOIN "transaction" t ON t.id = i.transaction_id
JOIN unit u ON u.code = i.unit
WHERE i.deleted_at IS NULL AND t.deleted_at IS NULL;
