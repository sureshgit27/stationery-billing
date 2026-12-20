from typing import Any
from mysql.connector.pooling import PooledMySQLConnection
from app.database import execute_query, QueryResult

from typing import Literal


from app.database import (
    fetch_one,
    fetch_all,
    execute_query,
    QueryResult,
)

from app.schemas import (
    ProductQueryParams,
    ProductListResponse,
    ProductCreate,
)



# ========================================
# CATEGORY CRUD
# ========================================


# 1. Get all categories
def get_categories(
    connection: PooledMySQLConnection,
) -> list[dict]:

    query = """
        SELECT id, name, created_at
        FROM categories
        ORDER BY name ASC
    """

    return fetch_all(connection, query)


# 2. Get category by ID
def get_category_by_id(
    connection: PooledMySQLConnection,
    category_id: int,
) -> dict | None:

    query = """
        SELECT id, name, created_at
        FROM categories
        WHERE id = %s
    """

    return fetch_one(
        connection,
        query,
        (category_id,),
    )


# 3. Get category by name
def get_category_by_name(
    connection: PooledMySQLConnection,
    name: str,
) -> dict | None:

    query = """
        SELECT id, name, created_at
        FROM categories
        WHERE name = %s
    """

    return fetch_one(
        connection,
        query,
        (name,),
    )


# 4. Create category
def create_category(
    connection: PooledMySQLConnection,
    name: str,
) -> int:

    query = """
        INSERT INTO categories (name)
        VALUES (%s)
    """

    result = execute_query(
        connection,
        query,
        (name,),
    )

    if result.lastrowid is None:
        raise RuntimeError(
            "Category ID was not generated"
        )

    return result.lastrowid


# 5. Update category
def update_category(
    connection: PooledMySQLConnection,
    category_id: int,
    name: str,
) -> QueryResult:

    query = """
        UPDATE categories
        SET name = %s
        WHERE id = %s
    """

    return execute_query(
        connection,
        query,
        (name, category_id),
    )


# 6. Delete category
def delete_category(
    connection: PooledMySQLConnection,
    category_id: int,
) -> QueryResult:

    query = """
        DELETE FROM categories
        WHERE id = %s
    """

    return execute_query(
        connection,
        query,
        (category_id,),
    )


# 7. Lock category
def lock_category_by_id(
    connection: PooledMySQLConnection,
    category_id: int,
) -> dict | None:

    query = """
        SELECT id, name, created_at
        FROM categories
        WHERE id = %s
        FOR UPDATE
    """

    return fetch_one(
        connection,
        query,
        (category_id,),
    )


# ==========================================
# PRODUCT UPDATE COLUMNS
# ==========================================

PRODUCT_UPDATE_COLUMNS = frozenset({
    "sku",
    "barcode",
    "name",
    "category_id",
    "brand",
    "unit",
    "hsn_code",
    "cost_price",
    "selling_price",
    "tax_rate",
    "low_stock_threshold",
    "is_active",
})


# ==========================================
# BUILD PRODUCT UPDATE QUERY
# ==========================================

def build_product_update_query(
    product_id: int,
    updates: dict[str, Any],
) -> tuple[str, tuple[Any, ...]]:

    if not updates:
        raise ValueError(
            "At least one update field is required"
        )

    invalid_columns = (
        set(updates) - PRODUCT_UPDATE_COLUMNS
    )

    if invalid_columns:

        invalid_fields = ", ".join(
            sorted(invalid_columns)
        )

        raise ValueError(
            f"Invalid product update fields: {invalid_fields}"
        )

    assignments = []
    values = []

    for column, value in updates.items():

        assignments.append(f"{column} = %s")
        values.append(value)

    set_clause = ", ".join(assignments)

    query = (
        f"UPDATE products "
        f"SET {set_clause} "
        f"WHERE id = %s"
    )

    params = tuple(values) + (product_id,)

    return query, params


# ==========================================
# UPDATE PRODUCT
# ==========================================

def update_product(
    connection: PooledMySQLConnection,
    product_id: int,
    updates: dict[str, Any],
) -> QueryResult:

    if not connection.in_transaction:
        raise RuntimeError(
            "Product update requires an active transaction"
        )

    query, params = build_product_update_query(
        product_id,
        updates,
    )

    return execute_query(
        connection,
        query,
        params,
    )


# ==========================================
# PRODUCT INVENTORY DEPENDENCIES
# ==========================================

def get_product_inventory_dependencies(
    connection: PooledMySQLConnection,
    product_id: int,
) -> dict[str, bool]:

    if not connection.in_transaction:
        raise RuntimeError(
            "Inventory dependency checking requires "
            "an active transaction"
        )

    query = """
        SELECT
            EXISTS (
                SELECT 1
                FROM stock_movements
                WHERE product_id = %s
            ) AS has_stock_movements,

            EXISTS (
                SELECT 1
                FROM product_units
                WHERE product_id = %s
            ) AS has_product_units,

            EXISTS (
                SELECT 1
                FROM invoice_items
                WHERE product_id = %s
            ) AS has_invoice_items
    """

    params = (
        product_id,
        product_id,
        product_id,
    )

    result = fetch_one(
        connection,
        query,
        params,
    )

    if result is None:
        raise RuntimeError(
            "Inventory dependencies could not be retrieved"
        )

    return {
        "has_stock_movements": bool(
            result["has_stock_movements"]
        ),
        "has_product_units": bool(
            result["has_product_units"]
        ),
        "has_invoice_items": bool(
            result["has_invoice_items"]
        ),
    }


# ==========================================
# PRODUCT READ OPERATIONS
# ==========================================

PRODUCT_SELECT_QUERY = """
    SELECT
        p.id,
        p.sku,
        p.barcode,
        p.name,
        p.category_id,
        c.name AS category_name,
        p.brand,
        p.unit,
        p.hsn_code,
        p.cost_price,
        p.selling_price,
        p.tax_rate,
        p.stock_qty,
        p.low_stock_threshold,
        p.is_active,
        p.created_at,
        p.updated_at,
        CASE
            WHEN p.stock_qty < p.low_stock_threshold
            THEN 1
            ELSE 0
        END AS is_low_stock
    FROM products AS p
    INNER JOIN categories AS c
        ON p.category_id = c.id
"""


def build_product_filters(
    params: ProductQueryParams,
) -> tuple[str, tuple]:

    conditions = ["p.is_active = %s"]

    values = [params.is_active]

    if params.category_id is not None:
        conditions.append("p.category_id = %s")
        values.append(params.category_id)

    if params.search is not None:
        # Match literal text, not user-supplied LIKE wildcards.
        escaped = (
            params.search.replace("!", "!!")
            .replace("%", "!%")
            .replace("_", "!_")
        )
        pattern = f"%{escaped}%"
        conditions.append(
            "(p.name LIKE %s ESCAPE '!' "
            "OR p.sku LIKE %s ESCAPE '!' "
            "OR p.barcode LIKE %s ESCAPE '!' "
            "OR p.brand LIKE %s ESCAPE '!')"
        )
        values.extend((pattern,) * 4)

    where_clause = " WHERE " + " AND ".join(conditions)

    return where_clause, tuple(values)

def get_products(
    connection: PooledMySQLConnection,
    params: ProductQueryParams,
) -> list[dict]:

    where_clause, values = build_product_filters(params)

    query = (
        PRODUCT_SELECT_QUERY
        + where_clause
        + """
            ORDER BY p.id ASC
            LIMIT %s OFFSET %s
        """
    )

    query_params = values + (
        params.page_size,
        params.offset,
    )

    return fetch_all(
        connection,
        query,
        query_params,
    )


def count_products(
    connection: PooledMySQLConnection,
    params: ProductQueryParams,
) -> int:

    where_clause, values = build_product_filters(params)

    query = """
        SELECT COUNT(*) AS total
        FROM products AS p
        INNER JOIN categories AS c
            ON p.category_id = c.id
    """ + where_clause

    result = fetch_one(
        connection,
        query,
        values,
    )

    return int(result["total"]) if result else 0

def get_product_by_id(
    connection: PooledMySQLConnection,
    product_id: int,
) -> dict | None:

    query = (
        PRODUCT_SELECT_QUERY
        + " WHERE p.id = %s"
    )

    return fetch_one(
        connection,
        query,
        (product_id,),
    )


def lock_product_by_id(
    connection: PooledMySQLConnection,
    product_id: int,
) -> dict | None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Product locking requires an active transaction"
        )

    query = """
        SELECT *
        FROM products
        WHERE id = %s
        FOR UPDATE
    """

    return fetch_one(
        connection,
        query,
        (product_id,),
    )


def get_product_by_sku(
    connection: PooledMySQLConnection,
    sku: str,
) -> dict | None:

    query = (
        PRODUCT_SELECT_QUERY
        + " WHERE p.sku = %s"
    )

    return fetch_one(
        connection,
        query,
        (sku,),
    )


def get_product_by_barcode(
    connection: PooledMySQLConnection,
    barcode: str,
) -> dict | None:

    query = (
        PRODUCT_SELECT_QUERY
        + " WHERE p.barcode = %s"
    )

    return fetch_one(
        connection,
        query,
        (barcode,),
    )


def get_paginated_products(
    connection: PooledMySQLConnection,
    params: ProductQueryParams,
) -> ProductListResponse:

    total = count_products(
        connection,
        params,
    )

    products = get_products(
        connection,
        params,
    )

    total_pages = (
        total + params.page_size - 1
    ) // params.page_size

    return ProductListResponse(
        total=total,
        page=params.page,
        page_size=params.page_size,
        total_pages=total_pages,
        has_next=params.page < total_pages,
        has_previous=total_pages > 0 and params.page > 1,
        products=products,
    )



# ==========================================
# PRODUCT WRITE OPERATIONS
# ==========================================

def insert_product(
    connection: PooledMySQLConnection,
    product: ProductCreate,
) -> int:

    query = """
        INSERT INTO products (
            sku,
            barcode,
            name,
            category_id,
            brand,
            unit,
            hsn_code,
            cost_price,
            selling_price,
            tax_rate,
            stock_qty,
            low_stock_threshold,
            is_active
        )
        VALUES (
            %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s,
            %s, %s, %s
        )
    """

    params = (
        product.sku,
        product.barcode,
        product.name,
        product.category_id,
        product.brand,
        product.unit,
        product.hsn_code,
        product.cost_price,
        product.selling_price,
        product.tax_rate,
        product.stock_qty,
        product.low_stock_threshold,
        product.is_active,
    )

    result = execute_query(
        connection,
        query,
        params,
    )

    if result.lastrowid is None:
        raise RuntimeError(
            "Product ID was not generated"
        )

    return result.lastrowid



# ==========================================
# STOCK MOVEMENT OPERATIONS
# ==========================================

MovementType = Literal[
    "opening",
    "purchase",
    "sale",
    "return",
    "cancellation",
    "adjustment",
]


def create_stock_movement(
    connection: PooledMySQLConnection,
    *,
    product_id: int,
    movement_type: MovementType,
    quantity_change: int,
    stock_before: int,
    stock_after: int,
    invoice_id: int | None = None,
    return_id: int | None = None,
    user_id: int | None = None,
    remarks: str | None = None,
) -> int:

    if quantity_change == 0:
        raise ValueError(
            "Quantity change cannot be zero"
        )

    if stock_before < 0 or stock_after < 0:
        raise ValueError(
            "Stock quantities cannot be negative"
        )

    if stock_after != stock_before + quantity_change:
        raise ValueError(
            "Stock movement calculation is incorrect"
        )

    query = """
        INSERT INTO stock_movements (
            product_id,
            invoice_id,
            return_id,
            user_id,
            movement_type,
            quantity_change,
            stock_before,
            stock_after,
            remarks
        )
        VALUES (
            %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s
        )
    """

    params = (
        product_id,
        invoice_id,
        return_id,
        user_id,
        movement_type,
        quantity_change,
        stock_before,
        stock_after,
        remarks,
    )

    result = execute_query(
        connection,
        query,
        params,
    )

    if result.lastrowid is None:
        raise RuntimeError(
            "Stock movement ID was not generated"
        )

    return result.lastrowid


# ==========================================
# STOCK MOVEMENT OPERATIONS
# ==========================================

MovementType = Literal[
    "opening",
    "purchase",
    "sale",
    "return",
    "cancellation",
    "adjustment",
]


def create_stock_movement(
    connection: PooledMySQLConnection,
    *,
    product_id: int,
    movement_type: MovementType,
    quantity_change: int,
    stock_before: int,
    stock_after: int,
    invoice_id: int | None = None,
    return_id: int | None = None,
    user_id: int | None = None,
    remarks: str | None = None,
) -> int:

    if quantity_change == 0:
        raise ValueError(
            "Quantity change cannot be zero"
        )

    if stock_before < 0 or stock_after < 0:
        raise ValueError(
            "Stock quantities cannot be negative"
        )

    if stock_after != stock_before + quantity_change:
        raise ValueError(
            "Stock movement calculation is incorrect"
        )

    query = """
        INSERT INTO stock_movements (
            product_id,
            invoice_id,
            return_id,
            user_id,
            movement_type,
            quantity_change,
            stock_before,
            stock_after,
            remarks
        )
        VALUES (
            %s, %s, %s,
            %s, %s, %s,
            %s, %s, %s
        )
    """

    params = (
        product_id,
        invoice_id,
        return_id,
        user_id,
        movement_type,
        quantity_change,
        stock_before,
        stock_after,
        remarks,
    )

    result = execute_query(
        connection,
        query,
        params,
    )

    if result.lastrowid is None:
        raise RuntimeError(
            "Stock movement ID was not generated"
        )

    return result.lastrowid



def soft_delete_product(
    connection: PooledMySQLConnection,
    product_id: int,
) -> QueryResult:
    """
    Mark an active product as inactive.

    The product record, stock quantity and historical
    relationships are preserved.

    Transaction management belongs to the caller.
    """

    if not connection.in_transaction:
        raise RuntimeError(
            "Product soft deletion requires an active transaction"
        )

    query = """
        UPDATE products
        SET is_active = FALSE
        WHERE id = %s
          AND is_active = TRUE
    """

    params = (product_id,)

    return execute_query(
        connection,
        query,
        params,
    )
