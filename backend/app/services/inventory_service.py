from typing import Any

from mysql.connector import Error, errorcode
from mysql.connector.pooling import PooledMySQLConnection

from app.database import transaction

from app.schemas import (
    ProductCreate,
    ProductUpdate,
    ProductResponse,
)

from app.crud import (
    lock_category_by_id,
    lock_product_by_id,
    get_product_by_id,
    get_product_by_sku,
    get_product_by_barcode,
    insert_product,
    create_stock_movement,
    get_product_inventory_dependencies,
    update_product as update_product_record,
    soft_delete_product as soft_delete_product_record,
)



# ==========================================
# INVENTORY SERVICE EXCEPTIONS
# ==========================================

class InventoryServiceError(Exception):
    """Base exception for inventory service errors."""
    pass


class CategoryNotFoundError(InventoryServiceError):
    """Raised when the selected category does not exist."""
    pass


class DuplicateProductError(InventoryServiceError):
    """Base exception for duplicate product identifiers."""
    pass


class DuplicateSKUError(DuplicateProductError):
    """Raised when a product SKU already exists."""
    pass


class DuplicateBarcodeError(DuplicateProductError):
    """Raised when a product barcode already exists."""
    pass

class BaseUnitChangeError(InventoryServiceError):
    """Raised when a base unit change is unsafe."""
    pass

class ProductNotFoundError(InventoryServiceError):
    """Raised when the requested product does not exist."""
    pass



# ==========================================
# INVENTORY SERVICE VALIDATION
# ==========================================

def validate_category(
    connection: PooledMySQLConnection,
    category_id: int,
) -> dict:

    if not connection.in_transaction:
        raise RuntimeError(
            "Category validation requires an active transaction"
        )

    category = lock_category_by_id(
        connection,
        category_id,
    )

    if category is None:
        raise CategoryNotFoundError(
            f"Category with ID {category_id} does not exist"
        )

    return category


def validate_category_change(
    connection: PooledMySQLConnection,
    existing_product: dict[str, Any],
    updates: dict[str, Any],
) -> None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Category change validation requires "
            "an active transaction"
        )

    # Category was not submitted
    if "category_id" not in updates:
        return

    current_category_id = existing_product["category_id"]

    new_category_id = updates["category_id"]

    # Category remains unchanged
    if new_category_id == current_category_id:
        return

    # Validate and lock the new category
    validate_category(
        connection,
        new_category_id,
    )


def validate_product_identifiers(
    connection: PooledMySQLConnection,
    sku: str,
    barcode: str | None = None,
) -> None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Product identifier validation requires an active transaction"
        )

    existing_sku = get_product_by_sku(
        connection,
        sku,
    )

    if existing_sku is not None:
        raise DuplicateSKUError(
            f"Product with SKU '{sku}' already exists"
        )

    if barcode is not None:

        existing_barcode = get_product_by_barcode(
            connection,
            barcode,
        )

        if existing_barcode is not None:
            raise DuplicateBarcodeError(
                f"Product with barcode '{barcode}' already exists"
            )



def validate_product_identifier_changes(
    connection: PooledMySQLConnection,
    existing_product: dict[str, Any],
    updates: dict[str, Any],
) -> None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Product identifier change validation "
            "requires an active transaction"
        )

    product_id = existing_product["id"]

    # ======================================
    # VALIDATE SKU CHANGE
    # ======================================

    if "sku" in updates:

        new_sku = updates["sku"]

        current_sku = existing_product["sku"]

        if new_sku != current_sku:

            matched_product = get_product_by_sku(
                connection,
                new_sku,
            )

            if (
                matched_product is not None
                and matched_product["id"] != product_id
            ):

                raise DuplicateSKUError(
                    f"Product with SKU '{new_sku}' "
                    "already exists"
                )

    # ======================================
    # VALIDATE BARCODE CHANGE
    # ======================================

    if "barcode" in updates:

        new_barcode = updates["barcode"]

        current_barcode = existing_product["barcode"]

        if (
            new_barcode is not None
            and new_barcode != current_barcode
        ):

            matched_product = get_product_by_barcode(
                connection,
                new_barcode,
            )

            if (
                matched_product is not None
                and matched_product["id"] != product_id
            ):

                raise DuplicateBarcodeError(
                    f"Product with barcode "
                    f"'{new_barcode}' already exists"
                )


def validate_base_unit_change(
    connection: PooledMySQLConnection,
    existing_product: dict[str, Any],
    updates: dict[str, Any],
) -> None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Base unit change validation requires "
            "an active transaction"
        )

    # Unit was not submitted

    if "unit" not in updates:
        return

    current_unit = existing_product["unit"]

    new_unit = updates["unit"]

    # Unit remains unchanged

    if new_unit == current_unit:
        return

    # Prevent changes when stock exists

    if existing_product["stock_qty"] != 0:
        raise BaseUnitChangeError(
            "Cannot change base unit while "
            "stock quantity is not zero"
        )

    # Check inventory dependencies

    dependencies = get_product_inventory_dependencies(
        connection,
        existing_product["id"],
    )

    # Protect stock movement history

    if dependencies["has_stock_movements"]:
        raise BaseUnitChangeError(
            "Cannot change base unit because "
            "stock movement history exists"
        )

    # Protect bulk unit conversions

    if dependencies["has_product_units"]:
        raise BaseUnitChangeError(
            "Cannot change base unit because "
            "product unit variations exist"
        )

    # Protect invoice history

    if dependencies["has_invoice_items"]:
        raise BaseUnitChangeError(
            "Cannot change base unit because "
            "invoice item history exists"
        )


# ==========================================
# PRODUCT RECORD CREATION
# ==========================================

def _create_product_record(
    connection: PooledMySQLConnection,
    product: ProductCreate,
) -> int:

    if not connection.in_transaction:
        raise RuntimeError(
            "Product creation requires an active transaction"
        )

    # Step 1: Validate category
    validate_category(
        connection,
        product.category_id,
    )

    # Step 2: Validate SKU and barcode
    validate_product_identifiers(
        connection,
        sku=product.sku,
        barcode=product.barcode,
    )

    # Step 3: Insert product
    product_id = insert_product(
        connection,
        product,
    )

    # Step 4: Return generated product ID
    return product_id



# ==========================================
# OPENING STOCK MOVEMENT
# ==========================================

def _create_opening_stock_movement(
    connection: PooledMySQLConnection,
    product_id: int,
    stock_qty: int,
    user_id: int | None = None,
) -> int | None:

    if not connection.in_transaction:
        raise RuntimeError(
            "Opening stock movement requires an active transaction"
        )

    if stock_qty < 0:
        raise ValueError(
            "Opening stock cannot be negative"
        )

    # No movement is required for zero stock
    if stock_qty == 0:
        return None

    # Create opening stock movement
    movement_id = create_stock_movement(
        connection,
        product_id=product_id,
        movement_type="opening",
        quantity_change=stock_qty,
        stock_before=0,
        stock_after=stock_qty,
        user_id=user_id,
        remarks="Opening stock on product creation",
    )

    return movement_id



# ==========================================
# PUBLIC PRODUCT CREATION SERVICE
# ==========================================

def create_product(
    connection: PooledMySQLConnection,
    product: ProductCreate,
    user_id: int | None = None,
) -> ProductResponse:

    try:

        with transaction(connection):

            # Step 1: Validate and insert product
            product_id = _create_product_record(
                connection,
                product,
            )

            # Step 2: Record opening stock
            _create_opening_stock_movement(
                connection,
                product_id=product_id,
                stock_qty=product.stock_qty,
                user_id=user_id,
            )

            # Step 3: Retrieve created product
            saved_product = get_product_by_id(
                connection,
                product_id,
            )

            if saved_product is None:
                raise InventoryServiceError(
                    "Created product could not be retrieved"
                )

            # Step 4: Validate response
            response = ProductResponse.model_validate(
                saved_product
            )

        # Transaction committed successfully
        return response

    except Error as error:

        if error.errno == errorcode.ER_DUP_ENTRY:

            raise DuplicateProductError(
                "A product with the supplied SKU or barcode "
                "already exists"
            ) from error

        # Preserve unexpected database errors
        raise



# ==========================================
# ATOMIC PRODUCT UPDATE SERVICE
# ==========================================

def update_product(
    connection: PooledMySQLConnection,
    product_id: int,
    product: ProductUpdate,
) -> ProductResponse:

    updates = product.model_dump(
        exclude_unset=True
    )

    try:

        with transaction(connection):

            # ==================================
            # 1. LOCK EXISTING PRODUCT
            # ==================================

            existing_product = lock_product_by_id(
                connection,
                product_id,
            )

            if existing_product is None:

                raise ProductNotFoundError(
                    f"Product with ID {product_id} "
                    "does not exist"
                )


            # ==================================
            # 2. VALIDATE CATEGORY CHANGE
            # ==================================

            validate_category_change(
                connection,
                existing_product,
                updates,
            )


            # ==================================
            # 3. VALIDATE SKU AND BARCODE
            # ==================================

            validate_product_identifier_changes(
                connection,
                existing_product,
                updates,
            )


            # ==================================
            # 4. VALIDATE BASE UNIT CHANGE
            # ==================================

            validate_base_unit_change(
                connection,
                existing_product,
                updates,
            )


            # ==================================
            # 5. EXECUTE PRODUCT UPDATE
            # ==================================

            update_product_record(
                connection,
                product_id,
                updates,
            )


            # ==================================
            # 6. RETRIEVE UPDATED PRODUCT
            # ==================================

            saved_product = get_product_by_id(
                connection,
                product_id,
            )

            if saved_product is None:

                raise InventoryServiceError(
                    "Updated product could not "
                    "be retrieved"
                )


            # ==================================
            # 7. VALIDATE RESPONSE
            # ==================================

            response = ProductResponse.model_validate(
                saved_product
            )


        # ======================================
        # TRANSACTION COMMITTED SUCCESSFULLY
        # ======================================

        return response


    except Error as error:

        if error.errno == errorcode.ER_DUP_ENTRY:

            raise DuplicateProductError(
                "A product with the supplied "
                "SKU or barcode already exists"
            ) from error

        raise



def soft_delete_product(
    connection: PooledMySQLConnection,
    product_id: int,
) -> None:
    """
    Atomically deactivate an existing product.

    Already inactive products are treated as
    successful no-op operations.

    Product stock, identifiers and historical
    relationships are preserved.
    """

    with transaction(connection):

        existing_product = lock_product_by_id(
            connection,
            product_id,
        )

        if existing_product is None:
            raise ProductNotFoundError(
                f"Product with ID {product_id} does not exist"
            )

        if not existing_product["is_active"]:
            return

        result = soft_delete_product_record(
            connection,
            product_id,
        )

        if result.rowcount != 1:
            raise InventoryServiceError(
                "Product soft deletion failed: "
                f"expected 1 affected row, "
                f"received {result.rowcount}"
            )
