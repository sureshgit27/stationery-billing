"""Parameterized customer-only SQL. No invoice rows are ever modified."""
from typing import Any

from mysql.connector.pooling import PooledMySQLConnection

from app.database import execute_query, fetch_all, fetch_one
from app.customer_schemas import CustomerCreate, CustomerListResponse, CustomerQueryParams

SELECT_CUSTOMER = """
    SELECT id, name, phone, gstin, address, state_code, is_active, created_at
    FROM customers
"""
WRITE_FIELDS = frozenset({"name", "phone", "gstin", "address", "state_code", "is_active"})


def build_customer_filters(params: CustomerQueryParams) -> tuple[str, tuple]:
    clauses = ["is_active = %s"]
    values: list[Any] = [params.is_active]
    if params.search is not None:
        literal = params.search.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        pattern = f"%{literal}%"
        clauses.append("(name LIKE %s ESCAPE '!' OR phone LIKE %s ESCAPE '!' OR gstin LIKE %s ESCAPE '!')")
        values.extend((pattern,) * 3)
    return " WHERE " + " AND ".join(clauses), tuple(values)


def list_customers(connection: PooledMySQLConnection,
                   params: CustomerQueryParams) -> CustomerListResponse:
    where, values = build_customer_filters(params)
    count = fetch_one(connection, "SELECT COUNT(*) AS total FROM customers" + where, values)
    if count is None:
        raise RuntimeError("Customer count could not be retrieved")
    total = int(count["total"])
    rows = fetch_all(
        connection,
        SELECT_CUSTOMER + where + " ORDER BY id ASC LIMIT %s OFFSET %s",
        values + (params.page_size, params.offset),
    )
    pages = (total + params.page_size - 1) // params.page_size
    return CustomerListResponse(
        total=total, page=params.page, page_size=params.page_size,
        total_pages=pages, has_next=params.page < pages,
        has_previous=pages > 0 and params.page > 1, customers=rows,
    )


def read_customer(connection: PooledMySQLConnection, customer_id: int) -> dict | None:
    return fetch_one(connection, SELECT_CUSTOMER + " WHERE id = %s", (customer_id,))


def _require_transaction(connection: PooledMySQLConnection) -> None:
    if not connection.in_transaction:
        raise RuntimeError("Customer write/lock requires an active transaction")


def lock_customer(connection: PooledMySQLConnection, customer_id: int) -> dict | None:
    _require_transaction(connection)
    return fetch_one(connection, SELECT_CUSTOMER + " WHERE id = %s FOR UPDATE", (customer_id,))


def insert_customer(connection: PooledMySQLConnection, customer: CustomerCreate) -> int:
    _require_transaction(connection)
    result = execute_query(
        connection,
        """INSERT INTO customers (name, phone, gstin, address, state_code, is_active)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (customer.name, customer.phone, customer.gstin, customer.address,
         customer.state_code, customer.is_active),
    )
    if result.rowcount != 1 or not result.lastrowid:
        raise RuntimeError("Customer insert did not return a valid ID")
    return result.lastrowid


def update_customer(connection: PooledMySQLConnection, customer_id: int,
                    changes: dict[str, Any]) -> None:
    _require_transaction(connection)
    if not changes or set(changes) - WRITE_FIELDS:
        raise ValueError("Invalid customer update fields")
    assignments = ", ".join(f"{name} = %s" for name in changes)
    result = execute_query(
        connection, f"UPDATE customers SET {assignments} WHERE id = %s",
        (*changes.values(), customer_id),
    )
    if result.rowcount not in (0, 1):
        raise RuntimeError("Unexpected number of updated customers")


def deactivate_customer(connection: PooledMySQLConnection, customer_id: int) -> None:
    _require_transaction(connection)
    result = execute_query(
        connection, "UPDATE customers SET is_active = FALSE WHERE id = %s AND is_active = TRUE",
        (customer_id,),
    )
    if result.rowcount != 1:
        raise RuntimeError("Customer deactivation failed")
