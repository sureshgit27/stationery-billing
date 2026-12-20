import logging
from collections.abc import Generator

import mysql.connector
from mysql.connector import Error
from mysql.connector.pooling import (
    MySQLConnectionPool,
    PooledMySQLConnection,
)
from fastapi import HTTPException, status

from app.config import settings


logger = logging.getLogger(__name__)

connection_pool: MySQLConnectionPool | None = None


def initialize_pool() -> None:
    global connection_pool

    if connection_pool is not None:
        return

    try:
        connection_pool = MySQLConnectionPool(
            pool_name="stationery_pool",
            pool_size=settings.db_pool_size,
            pool_reset_session=True,
            host=settings.db_host,
            port=settings.db_port,
            user=settings.db_user,
            password=settings.db_password.get_secret_value(),
            database=settings.db_name,
            autocommit=False,
            connection_timeout=5,
            charset="utf8mb4",
            time_zone="+00:00",
        )

        logger.info("MySQL connection pool initialized")

    except Error:
        logger.exception(
            "Failed to initialize MySQL connection pool"
        )
        raise


def get_db_connection() -> Generator[
    PooledMySQLConnection, None, None
]:
    connection = None

    try:
        if connection_pool is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Database pool is unavailable",
            )

        connection = connection_pool.get_connection()

    except Error as exc:
        logger.exception("Database connection unavailable")

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database temporarily unavailable",
        ) from exc

    try:
        yield connection

    finally:
        if connection is not None:
            try:
                if connection.in_transaction:
                    connection.rollback()

            except Error:
                logger.exception("Database rollback failed")

            finally:
                try:
                    connection.close()

                except Error:
                    logger.exception(
                        "Failed to return connection to pool"
                    )



import logging

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import mysql.connector

from mysql.connector import Error
from mysql.connector.cursor import MySQLCursorDict
from mysql.connector.pooling import (
    MySQLConnectionPool,
    PooledMySQLConnection,
)

from fastapi import HTTPException, status

from app.config import settings


# ----------------------------------------
# Database cursor context manager
# ----------------------------------------

@contextmanager
def get_cursor(
    connection: PooledMySQLConnection,
) -> Generator[MySQLCursorDict, None, None]:

    cursor = connection.cursor(
        dictionary=True,
        buffered=True,
    )

    try:
        yield cursor

    finally:
        cursor.close()


# ----------------------------------------
# Fetch a single record
# ----------------------------------------

def fetch_one(
    connection: PooledMySQLConnection,
    query: str,
    params: tuple[Any, ...] = (),
) -> dict[str, Any] | None:

    with get_cursor(connection) as cursor:

        cursor.execute(query, params)

        return cursor.fetchone()


# ----------------------------------------
# Fetch multiple records
# ----------------------------------------

def fetch_all(
    connection: PooledMySQLConnection,
    query: str,
    params: tuple[Any, ...] = (),
) -> list[dict[str, Any]]:

    with get_cursor(connection) as cursor:

        cursor.execute(query, params)

        return cursor.fetchall()

# ----------------------------------------
# Query execution result
# ----------------------------------------

@dataclass(frozen=True)
class QueryResult:

    rowcount: int
    lastrowid: int | None


# ----------------------------------------
# Execute INSERT, UPDATE or DELETE
# ----------------------------------------

def execute_query(
    connection: PooledMySQLConnection,
    query: str,
    params: tuple[Any, ...] = (),
) -> QueryResult:

    with get_cursor(connection) as cursor:

        cursor.execute(query, params)

        return QueryResult(
            rowcount=cursor.rowcount,
            lastrowid=cursor.lastrowid or None,
        )

# ----------------------------------------
# Transaction context manager
# ----------------------------------------

@contextmanager
def transaction(
    connection: PooledMySQLConnection,
) -> Generator[PooledMySQLConnection, None, None]:

    if connection.in_transaction:
        raise RuntimeError(
            "A transaction is already active"
        )

    connection.start_transaction()

    try:
        yield connection

        connection.commit()

    except BaseException:

        try:
            connection.rollback()

        except Error:
            logger.exception(
                "Transaction rollback failed"
            )

        raise

