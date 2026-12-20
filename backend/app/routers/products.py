"""Product management API; inventory writes remain owned by the service."""
import logging
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from mysql.connector import Error
from mysql.connector.pooling import PooledMySQLConnection

from app import crud
from app.database import get_db_connection
from app.schemas import (
    ProductCreate,
    ProductListResponse,
    ProductQueryParams,
    ProductResponse,
    ProductUpdate,
)
from app.services import inventory_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/products", tags=["Products"])

DatabaseConnection = Annotated[
    PooledMySQLConnection, Depends(get_db_connection)
]
ProductID = Annotated[int, Path(gt=0, le=18446744073709551615)]


@contextmanager
def translate_product_errors():
    """Translate known business and connector errors without leaking SQL."""
    try:
        yield
    except (
        inventory_service.ProductNotFoundError,
        inventory_service.CategoryNotFoundError,
    ) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (
        inventory_service.DuplicateProductError,
        inventory_service.BaseUnitChangeError,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno == 1062:
            raise HTTPException(
                status_code=409, detail="Product SKU or barcode already exists"
            ) from exc
        if exc.errno == 1452:
            raise HTTPException(
                status_code=409, detail="Referenced record is unavailable"
            ) from exc
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            logger.exception("Temporary product database failure")
            raise HTTPException(
                status_code=503, detail="Database temporarily unavailable"
            ) from exc
        logger.exception("Unexpected product database failure")
        raise HTTPException(
            status_code=500, detail="An unexpected database error occurred"
        ) from exc
    except inventory_service.InventoryServiceError as exc:
        logger.exception("Unexpected inventory service failure")
        raise HTTPException(
            status_code=500, detail="An unexpected inventory error occurred"
        ) from exc


@router.get("", response_model=ProductListResponse)
def list_products(
    params: Annotated[ProductQueryParams, Query()],
    connection: DatabaseConnection,
):
    """List products; search name, SKU, barcode or brand by literal text."""
    with translate_product_errors():
        # The count and page must observe the same snapshot. The dependency
        # also rolls back/returns the pooled connection on exceptional exits.
        if connection.in_transaction:
            raise RuntimeError("Product listing requires a fresh connection")
        connection.start_transaction(
            isolation_level="REPEATABLE READ",
            readonly=True,
        )
        try:
            return crud.get_paginated_products(connection, params)
        finally:
            connection.rollback()


@router.get("/{product_id}", response_model=ProductResponse)
def read_product(product_id: ProductID, connection: DatabaseConnection):
    """Retrieve an active or inactive product by its identifier."""
    with translate_product_errors():
        product = crud.get_product_by_id(connection, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return product


@router.post("", response_model=ProductResponse, status_code=201)
def add_product(product: ProductCreate, connection: DatabaseConnection):
    """Create product and opening stock movement in one service transaction."""
    with translate_product_errors():
        return inventory_service.create_product(connection, product)


@router.put("/{product_id}", response_model=ProductResponse)
def edit_product(
    product_id: ProductID,
    product: ProductUpdate,
    connection: DatabaseConnection,
):
    """Update supplied metadata fields; stock quantities cannot be edited here."""
    with translate_product_errors():
        return inventory_service.update_product(connection, product_id, product)


@router.delete("/{product_id}", status_code=204, response_class=Response)
def remove_product(product_id: ProductID, connection: DatabaseConnection):
    """Deactivate a product without deleting inventory or historical rows."""
    with translate_product_errors():
        inventory_service.soft_delete_product(connection, product_id)
    return Response(status_code=204)
