"""Parameterized users-table SQL. Never select password hashes into public DTOs."""
from typing import Any

from mysql.connector.pooling import PooledMySQLConnection

from app.auth_schemas import UserListResponse, UserQueryParams
from app.database import execute_query, fetch_all, fetch_one

PUBLIC = "id, username, role, is_active, created_at"
PRIVATE = PUBLIC + ", password_hash"
WRITE_FIELDS = frozenset({"role", "is_active", "password_hash"})


def get_user_by_username(connection: PooledMySQLConnection, username: str):
    return fetch_one(connection, f"SELECT {PRIVATE} FROM users WHERE username = %s", (username,))


def get_user_credentials(connection: PooledMySQLConnection, user_id: int):
    return fetch_one(connection, f"SELECT {PRIVATE} FROM users WHERE id = %s", (user_id,))


def get_public_user(connection: PooledMySQLConnection, user_id: int):
    return fetch_one(connection, f"SELECT {PUBLIC} FROM users WHERE id = %s", (user_id,))


def list_users(connection: PooledMySQLConnection, params: UserQueryParams):
    where, values = ("", ()) if params.is_active is None else (" WHERE is_active = %s", (params.is_active,))
    row = fetch_one(connection, "SELECT COUNT(*) AS total FROM users" + where, values)
    if row is None:
        raise RuntimeError("User count unavailable")
    total = int(row["total"])
    users = fetch_all(connection, f"SELECT {PUBLIC} FROM users" + where + " ORDER BY id LIMIT %s OFFSET %s",
                      values + (params.page_size, params.offset))
    pages = (total + params.page_size - 1) // params.page_size
    return UserListResponse(total=total, page=params.page, page_size=params.page_size, total_pages=pages,
                            has_next=params.page < pages, has_previous=pages > 0 and params.page > 1, users=users)


def _tx(connection):
    if not connection.in_transaction:
        raise RuntimeError("User write/lock requires an active transaction")


def lock_active_admin_ids(connection):
    _tx(connection)
    rows = fetch_all(connection, "SELECT id FROM users WHERE role = 'admin' AND is_active = TRUE ORDER BY id FOR UPDATE")
    return {row["id"] for row in rows}


def lock_all_user_ids(connection):
    _tx(connection)
    return {row["id"] for row in fetch_all(connection, "SELECT id FROM users ORDER BY id FOR UPDATE")}


def lock_user(connection, user_id):
    _tx(connection)
    return fetch_one(connection, f"SELECT {PRIVATE} FROM users WHERE id = %s FOR UPDATE", (user_id,))


def insert_user(connection, username: str, password_hash: str, role: str, is_active: bool = True) -> int:
    _tx(connection)
    result = execute_query(connection, "INSERT INTO users (username, password_hash, role, is_active) VALUES (%s, %s, %s, %s)",
                           (username, password_hash, role, is_active))
    if result.rowcount != 1 or not result.lastrowid:
        raise RuntimeError("User insert did not return an ID")
    return result.lastrowid


def update_user(connection, user_id: int, changes: dict[str, Any]):
    _tx(connection)
    if not changes or set(changes) - WRITE_FIELDS:
        raise ValueError("Invalid user update fields")
    assignments = ", ".join(f"{field} = %s" for field in changes)
    result = execute_query(connection, f"UPDATE users SET {assignments} WHERE id = %s",
                           (*changes.values(), user_id))
    if result.rowcount not in (0, 1):
        raise RuntimeError("Unexpected updated user count")


def deactivate_user(connection, user_id: int):
    _tx(connection)
    result = execute_query(connection, "UPDATE users SET is_active = FALSE WHERE id = %s AND is_active = TRUE", (user_id,))
    if result.rowcount != 1:
        raise RuntimeError("User deactivation failed")
