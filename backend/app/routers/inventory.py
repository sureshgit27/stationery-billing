"""Administrator inventory API. Cashier stock reads remain in catalog APIs."""
from contextlib import contextmanager
import logging
from typing import Annotated
from fastapi import APIRouter, HTTPException, Path, Query
from mysql.connector import Error
from pydantic import ValidationError

from app import inventory_crud
from app.dependencies import AdminUser, DatabaseConnection
from app.inventory_schemas import (
    StockChange, StockList, StockQuery, StockSummary, Movement, MovementList,
    MovementQuery, ReconciliationQuery, ReconciliationList,
)
from app.services import stock_service as service

router = APIRouter(prefix="/api/inventory", tags=["Inventory"])
logger = logging.getLogger(__name__)


@contextmanager
def translate():
    try:
        yield
    except service.StockConflict as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except service.StockNotFound as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except service.StockForbidden as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            raise HTTPException(503, detail="Database temporarily unavailable; verify stock history before retrying") from exc
        logger.error("Inventory database failure: %s", exc.errno)
        raise HTTPException(500, detail="Inventory operation failed; verify stock history before retrying") from exc
    except (RuntimeError, ValidationError):
        logger.exception("Inventory operation failed")
        raise HTTPException(500, detail="Inventory operation failed; verify stock history before retrying") from None


@router.get("/summary", response_model=StockSummary)
def summary(user: AdminUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        return inventory_crud.summary(conn)


@router.get("/products", response_model=StockList)
def products(params: Annotated[StockQuery, Query()], user: AdminUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        return inventory_crud.list_stock(conn, params)


@router.get("/movements", response_model=MovementList)
def movements(params: Annotated[MovementQuery, Query()], user: AdminUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        return inventory_crud.list_movements(conn, params)


@router.get("/movements/{movement_id}", response_model=Movement)
def movement(movement_id: Annotated[int, Path(gt=0, le=18446744073709551615)], user: AdminUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        row = inventory_crud.read_movement(conn, movement_id)
        if row is None:
            raise HTTPException(404, detail="Stock movement not found")
        return row


@router.post("/movements", response_model=Movement, status_code=201)
def change(change: StockChange, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.change_stock(conn, user, change)


@router.get("/reconciliation", response_model=ReconciliationList)
def reconciliation(params: Annotated[ReconciliationQuery, Query()], user: AdminUser, conn: DatabaseConnection):
    with translate(), service.read_snapshot(conn):
        return inventory_crud.reconcile(conn, params)
