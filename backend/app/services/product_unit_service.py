"""Atomic product unit management, without stock or historical row changes."""
from mysql.connector.pooling import PooledMySQLConnection

from app import product_unit_crud as units
from app.crud import lock_product_by_id
from app.database import transaction
from app.product_unit_schemas import ProductUnitCreate, ProductUnitResponse, ProductUnitUpdate


class ProductUnitError(Exception):
    """Base exception for expected product unit service errors."""


class ParentProductNotFoundError(ProductUnitError):
    pass


class ProductUnitNotFoundError(ProductUnitError):
    pass


class ProductUnitConflictError(ProductUnitError):
    pass


def _lock_parent(connection, product_id):
    parent = lock_product_by_id(connection, product_id)
    if parent is None:
        raise ParentProductNotFoundError("Product not found")
    return parent


def _lock_unit(connection, product_id, unit_id):
    unit = units.lock_unit(connection, product_id, unit_id)
    if unit is None:
        raise ProductUnitNotFoundError("Product unit not found")
    return unit


def _response(connection, product_id, unit_id):
    row = units.read_unit(connection, product_id, unit_id)
    if row is None:
        raise RuntimeError("Saved product unit could not be retrieved")
    # Validate before transaction commit, so an invalid response rolls back.
    return ProductUnitResponse.model_validate(row)


def create_product_unit(connection: PooledMySQLConnection, product_id: int,
                        unit: ProductUnitCreate) -> ProductUnitResponse:
    with transaction(connection):
        parent = _lock_parent(connection, product_id)
        if not parent["is_active"]:
            raise ProductUnitConflictError("Cannot create a unit for an inactive product")
        unit_id = units.insert_unit(connection, product_id, unit)
        return _response(connection, product_id, unit_id)


def update_product_unit(connection: PooledMySQLConnection, product_id: int,
                        unit_id: int, unit: ProductUnitUpdate) -> ProductUnitResponse:
    changes = unit.model_dump(exclude_unset=True)
    with transaction(connection):
        # Lock order matches the existing sale fixture: product, then unit.
        parent = _lock_parent(connection, product_id)
        current = _lock_unit(connection, product_id, unit_id)
        if changes.get("is_active") is True and not parent["is_active"]:
            raise ProductUnitConflictError("Cannot activate a unit for an inactive product")

        changed_meaning = any(
            key in changes and changes[key] != current[key]
            for key in ("unit_name", "conversion_factor")
        )
        if changed_meaning and units.unit_has_history(connection, unit_id):
            raise ProductUnitConflictError(
                "Cannot change unit name or conversion factor after invoice use"
            )
        units.update_unit(connection, product_id, unit_id, changes)
        return _response(connection, product_id, unit_id)


def deactivate_product_unit(connection: PooledMySQLConnection, product_id: int,
                            unit_id: int) -> None:
    with transaction(connection):
        _lock_parent(connection, product_id)
        current = _lock_unit(connection, product_id, unit_id)
        if current["is_active"]:
            units.deactivate_unit(connection, product_id, unit_id)
