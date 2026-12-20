"""Nested product-unit administration and active SKU/barcode lookup."""
import logging
from contextlib import contextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import ValidationError
from mysql.connector import Error
from mysql.connector.pooling import PooledMySQLConnection

from app import crud, product_unit_crud as units
from app.database import get_db_connection
from app.product_unit_schemas import (
    ProductUnitCreate, ProductUnitLookup, ProductUnitResponse, ProductUnitUpdate,
)
from app.services import product_unit_service as service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["Product Units"])
DatabaseConnection = Annotated[PooledMySQLConnection, Depends(get_db_connection)]
ID = Annotated[int, Path(gt=0, le=18446744073709551615)]


@contextmanager
def translate_unit_errors():
    try:
        yield
    except (service.ParentProductNotFoundError, service.ProductUnitNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except service.ProductUnitConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno == 1062:
            raise HTTPException(
                status_code=409, detail="Unit SKU, barcode or unit name already exists"
            ) from exc
        if exc.errno == 1452:
            raise HTTPException(status_code=409, detail="Referenced record unavailable") from exc
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            logger.exception("Temporary product unit database error")
            raise HTTPException(status_code=503, detail="Database temporarily unavailable") from exc
        logger.exception("Unexpected product unit database error")
        raise HTTPException(status_code=500, detail="An unexpected database error occurred") from exc
    except (RuntimeError, ValidationError) as exc:
        logger.exception("Unexpected product unit service error")
        raise HTTPException(status_code=500, detail="An unexpected inventory error occurred") from exc


@router.get("/products/{product_id}/units", response_model=list[ProductUnitResponse])
def list_product_units(product_id: ID, connection: DatabaseConnection,
                       is_active: Annotated[bool | None, Query()] = None):
    """List all units by default; is_active=true/false filters unit status."""
    with translate_unit_errors():
        if connection.in_transaction:
            raise RuntimeError("Product unit listing requires a fresh connection")
        connection.start_transaction(isolation_level="REPEATABLE READ", readonly=True)
        try:
            if crud.get_product_by_id(connection, product_id) is None:
                raise HTTPException(status_code=404, detail="Product not found")
            return [ProductUnitResponse.model_validate(row)
                    for row in units.list_units(connection, product_id, is_active)]
        finally:
            connection.rollback()


@router.get("/products/{product_id}/units/{unit_id}", response_model=ProductUnitResponse)
def read_product_unit(product_id: ID, unit_id: ID, connection: DatabaseConnection):
    with translate_unit_errors():
        row = units.read_unit(connection, product_id, unit_id)
        if row is None:
            raise HTTPException(status_code=404, detail="Product unit not found")
        return ProductUnitResponse.model_validate(row)


@router.post("/products/{product_id}/units", response_model=ProductUnitResponse, status_code=201)
def add_product_unit(product_id: ID, unit: ProductUnitCreate, connection: DatabaseConnection):
    with translate_unit_errors():
        return service.create_product_unit(connection, product_id, unit)


@router.put("/products/{product_id}/units/{unit_id}", response_model=ProductUnitResponse)
def edit_product_unit(product_id: ID, unit_id: ID, unit: ProductUnitUpdate,
                      connection: DatabaseConnection):
    with translate_unit_errors():
        return service.update_product_unit(connection, product_id, unit_id, unit)


@router.delete("/products/{product_id}/units/{unit_id}", status_code=204, response_class=Response)
def remove_product_unit(product_id: ID, unit_id: ID, connection: DatabaseConnection):
    with translate_unit_errors():
        service.deactivate_product_unit(connection, product_id, unit_id)
    return Response(status_code=204)


@router.get("/product-units/lookup", response_model=ProductUnitResponse)
def lookup_product_unit(params: Annotated[ProductUnitLookup, Query()],
                        connection: DatabaseConnection):
    """Lookup exactly one SKU or barcode among active units of active products."""
    with translate_unit_errors():
        row = units.lookup_active_unit(connection, sku=params.sku, barcode=params.barcode)
        if row is None:
            raise HTTPException(status_code=404, detail="Active product unit not found")
        return ProductUnitResponse.model_validate(row)
