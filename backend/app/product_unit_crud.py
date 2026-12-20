"""Parameterized SQL for product_units. The service owns write transactions."""
from typing import Any

from mysql.connector.pooling import PooledMySQLConnection

from app.database import execute_query, fetch_all, fetch_one
from app.product_unit_schemas import ProductUnitCreate

SELECT_UNIT = """
    SELECT pu.id, pu.product_id, pu.sku, pu.barcode, pu.unit_name,
           pu.conversion_factor, pu.selling_price, pu.is_active,
           p.name AS product_name, p.unit AS base_unit,
           p.stock_qty AS base_stock_qty, p.is_active AS product_is_active
    FROM product_units AS pu
    INNER JOIN products AS p ON p.id = pu.product_id
"""

UPDATE_FIELDS = frozenset({
    "sku", "barcode", "unit_name", "conversion_factor", "selling_price", "is_active",
})


def list_units(connection: PooledMySQLConnection, product_id: int,
               is_active: bool | None = None) -> list[dict]:
    query = SELECT_UNIT + " WHERE pu.product_id = %s"
    params: tuple[Any, ...] = (product_id,)
    if is_active is not None:
        query += " AND pu.is_active = %s"
        params += (is_active,)
    query += " ORDER BY pu.id ASC"
    return fetch_all(connection, query, params)


def read_unit(connection: PooledMySQLConnection, product_id: int,
              unit_id: int) -> dict | None:
    return fetch_one(
        connection,
        SELECT_UNIT + " WHERE pu.product_id = %s AND pu.id = %s",
        (product_id, unit_id),
    )


def lookup_active_unit(connection: PooledMySQLConnection, *,
                       sku: str | None = None,
                       barcode: str | None = None) -> dict | None:
    if (sku is None) == (barcode is None):
        raise ValueError("Provide exactly one of sku or barcode")
    if sku is not None:
        condition, value = "pu.sku = %s", sku
    else:
        condition, value = "pu.barcode = %s", barcode
    query = SELECT_UNIT + " WHERE " + condition + """
        AND pu.is_active = TRUE AND p.is_active = TRUE
    """
    return fetch_one(connection, query, (value,))


def _require_transaction(connection: PooledMySQLConnection) -> None:
    if not connection.in_transaction:
        raise RuntimeError("Product unit write/lock requires an active transaction")


def lock_unit(connection: PooledMySQLConnection, product_id: int,
              unit_id: int) -> dict | None:
    _require_transaction(connection)
    return fetch_one(
        connection,
        "SELECT * FROM product_units WHERE product_id = %s AND id = %s FOR UPDATE",
        (product_id, unit_id),
    )


def unit_has_history(connection: PooledMySQLConnection, unit_id: int) -> bool:
    _require_transaction(connection)
    # Current locking read, not an older repeatable-read snapshot.
    return fetch_one(
        connection,
        "SELECT id FROM invoice_items WHERE product_unit_id = %s LIMIT 1 FOR UPDATE",
        (unit_id,),
    ) is not None


def insert_unit(connection: PooledMySQLConnection, product_id: int,
                unit: ProductUnitCreate) -> int:
    _require_transaction(connection)
    result = execute_query(
        connection,
        """
        INSERT INTO product_units
            (product_id, sku, barcode, unit_name, conversion_factor, selling_price, is_active)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        """,
        (product_id, unit.sku, unit.barcode, unit.unit_name,
         unit.conversion_factor, unit.selling_price, unit.is_active),
    )
    if result.rowcount != 1 or not result.lastrowid:
        raise RuntimeError("Product unit insert did not return a valid ID")
    return result.lastrowid


def update_unit(connection: PooledMySQLConnection, product_id: int,
                unit_id: int, changes: dict[str, Any]) -> None:
    _require_transaction(connection)
    if not changes or set(changes) - UPDATE_FIELDS:
        raise ValueError("Invalid product unit update fields")
    # Only whitelisted SQL column names are formatted; all values bind separately.
    assignments = ", ".join(f"{field} = %s" for field in changes)
    result = execute_query(
        connection,
        f"UPDATE product_units SET {assignments} WHERE product_id = %s AND id = %s",
        (*changes.values(), product_id, unit_id),
    )
    # MySQL can return zero affected rows for an unchanged update.
    if result.rowcount not in (0, 1):
        raise RuntimeError("Unexpected number of updated product units")


def deactivate_unit(connection: PooledMySQLConnection, product_id: int,
                    unit_id: int) -> None:
    _require_transaction(connection)
    result = execute_query(
        connection,
        "UPDATE product_units SET is_active = FALSE WHERE product_id = %s AND id = %s AND is_active = TRUE",
        (product_id, unit_id),
    )
    if result.rowcount != 1:
        raise RuntimeError("Product unit deactivation failed")
