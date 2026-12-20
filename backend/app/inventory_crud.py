"""Read-only inventory reporting and guarded stock updates."""
from app.database import fetch_one, fetch_all, execute_query
from app.inventory_schemas import (
    Movement, MovementList, ReconciliationList, StockList, StockSummary,
)

MOVEMENT_COLUMNS = ("id, product_id, invoice_id, return_id, user_id, movement_type, "
                    "quantity_change, stock_before, stock_after, remarks, created_at")


def _page(total, params):
    return dict(total=total, page=params.page, page_size=params.page_size,
                total_pages=(total+params.page_size-1)//params.page_size)


def _pattern(search):
    return "%" + search.replace("!", "!!").replace("%", "!%").replace("_", "!_") + "%"


def list_stock(conn, params):
    conditions, values = [], []
    if params.is_active is not None:
        conditions.append("is_active = %s")
        values.append(params.is_active)
    if params.category_id is not None:
        conditions.append("category_id = %s")
        values.append(params.category_id)
    if params.low_stock is not None:
        conditions.append("(stock_qty <= low_stock_threshold) = %s")
        values.append(params.low_stock)
    if params.search is not None:
        conditions.append("(name LIKE %s ESCAPE '!' OR sku LIKE %s ESCAPE '!' OR barcode LIKE %s ESCAPE '!' OR brand LIKE %s ESCAPE '!')")
        values.extend([_pattern(params.search)]*4)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = fetch_one(conn, "SELECT COUNT(*) AS total FROM products" + where, tuple(values))["total"]
    sql = """SELECT id AS product_id, sku, name AS product_name, category_id,
                    unit AS base_unit, stock_qty, low_stock_threshold, is_active,
                    (stock_qty <= low_stock_threshold) AS is_low_stock, cost_price,
                    stock_qty * cost_price AS stock_value,
                    (SELECT MAX(m.id) FROM stock_movements m WHERE m.product_id = products.id) AS last_movement_id
                    FROM products"""
    rows = fetch_all(conn, sql + where + " ORDER BY id LIMIT %s OFFSET %s",
                     (*values, params.page_size, params.offset))
    return StockList(**_page(total, params), products=rows)


def summary(conn):
    row = fetch_one(conn, """
      SELECT COUNT(*) AS total_products,
        COALESCE(SUM(is_active = TRUE), 0) AS active_products,
        COALESCE(SUM(is_active = FALSE), 0) AS inactive_products,
        COALESCE(SUM(is_active = TRUE AND stock_qty <= low_stock_threshold), 0) AS active_low_stock_products,
        COALESCE(SUM(is_active = TRUE AND stock_qty = 0), 0) AS active_out_of_stock_products,
        COALESCE(SUM(stock_qty), 0) AS total_stock,
        COALESCE(SUM(CASE WHEN is_active = TRUE THEN stock_qty ELSE 0 END), 0) AS active_stock,
        COALESCE(SUM(stock_qty * cost_price), 0) AS inventory_valuation,
        COALESCE(SUM(CASE WHEN is_active = TRUE THEN stock_qty * cost_price ELSE 0 END), 0) AS active_inventory_valuation
      FROM products
    """)
    return StockSummary.model_validate(row)


def list_movements(conn, params):
    conditions, values = [], []
    for key in ("product_id", "movement_type", "invoice_id", "return_id"):
        value = getattr(params, key)
        if value is not None:
            conditions.append(key + " = %s")
            values.append(value)
    if params.date_from:
        conditions.append("created_at >= %s")
        values.append(params.date_from)
    if params.date_to:
        conditions.append("created_at < %s")
        values.append(params.date_to)
    where = " WHERE " + " AND ".join(conditions) if conditions else ""
    total = fetch_one(conn, "SELECT COUNT(*) AS total FROM stock_movements" + where, tuple(values))["total"]
    rows = fetch_all(conn, "SELECT " + MOVEMENT_COLUMNS + " FROM stock_movements" + where
                     + " ORDER BY id DESC LIMIT %s OFFSET %s", (*values, params.page_size, params.offset))
    return MovementList(**_page(total, params), movements=rows)


def read_movement(conn, movement_id):
    row = fetch_one(conn, "SELECT " + MOVEMENT_COLUMNS + " FROM stock_movements WHERE id = %s", (movement_id,))
    return Movement.model_validate(row) if row is not None else None


# MySQL 8 window functions: previous movement's stock_after is authoritative
# in primary-key order, beginning at zero. Also verify net ledger quantity
# and every movement's arithmetic. No ledger changes are made by reporting.
RECONCILIATION = """
WITH ordered_movements AS (
  SELECT product_id, quantity_change, stock_before, stock_after,
         LAG(stock_after, 1, 0) OVER (PARTITION BY product_id ORDER BY id) AS previous_after
  FROM stock_movements
), ledger AS (
  SELECT product_id, COUNT(*) AS movement_count, SUM(quantity_change) AS ledger_quantity,
         SUM(CASE WHEN stock_before <> previous_after OR stock_after <> stock_before + quantity_change
                  OR quantity_change = 0 OR stock_before < 0 OR stock_after < 0 THEN 1 ELSE 0 END) AS broken_chain_count
  FROM ordered_movements GROUP BY product_id
), reconciliation AS (
  SELECT p.id AS product_id, p.sku, p.name AS product_name, p.stock_qty,
         COALESCE(l.movement_count, 0) AS movement_count,
         COALESCE(l.ledger_quantity, 0) AS ledger_quantity,
         COALESCE(l.broken_chain_count, 0) AS broken_chain_count,
         (p.stock_qty = COALESCE(l.ledger_quantity, 0)
          AND COALESCE(l.broken_chain_count, 0) = 0) AS in_sync
  FROM products p LEFT JOIN ledger l ON l.product_id = p.id
)
"""


def reconcile(conn, params):
    base_where = " WHERE product_id = %s" if params.product_id is not None else ""
    values = (params.product_id,) if params.product_id is not None else ()
    mismatch_where = base_where + (" AND " if base_where else " WHERE ") + "in_sync = FALSE"
    mismatch = fetch_one(conn, RECONCILIATION + "SELECT COUNT(*) AS total FROM reconciliation" + mismatch_where, values)["total"]
    where = mismatch_where if params.mismatches_only else base_where
    total = fetch_one(conn, RECONCILIATION + "SELECT COUNT(*) AS total FROM reconciliation" + where, values)["total"]
    rows = fetch_all(conn, RECONCILIATION + "SELECT * FROM reconciliation" + where + " ORDER BY product_id LIMIT %s OFFSET %s",
                     (*values, params.page_size, params.offset))
    return ReconciliationList(**_page(total, params), mismatched_products=mismatch, products=rows)


def lock_ledger(conn, product_id):
    if not conn.in_transaction:
        raise RuntimeError("Ledger locking requires an active transaction")
    # Current locking read, not an earlier repeatable-read snapshot. Product
    # row is already locked, making the check coherent with all stock writers.
    return fetch_all(conn, "SELECT id, quantity_change, stock_before, stock_after FROM stock_movements "
                     "WHERE product_id = %s ORDER BY id FOR UPDATE", (product_id,))


def update_stock(conn, product_id, before, after):
    if not conn.in_transaction:
        raise RuntimeError("Stock update requires an active transaction")
    result = execute_query(conn, "UPDATE products SET stock_qty = %s WHERE id = %s AND stock_qty = %s AND is_active = TRUE",
                           (after, product_id, before))
    if result.rowcount != 1:
        raise RuntimeError("Stock row changed unexpectedly")
