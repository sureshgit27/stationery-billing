"""Admin-only return recording (no payment gateway action)."""
from contextlib import contextmanager
import logging
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Path, Query
from mysql.connector import Error
from pydantic import ValidationError

from app import return_crud
from app.dependencies import AdminUser, DatabaseConnection
from app.return_schemas import ReturnCart, CreateReturn, ReturnQuote, ReturnAvailability, ReturnDetail, ReturnList, ReturnQuery
from app.services import return_service as service
from app.utils.calculations import CalculationError

router = APIRouter(prefix="/api/returns", tags=["Returns & Cancellation"])
ID = Annotated[int, Path(gt=0, le=18446744073709551615)]
logger = logging.getLogger(__name__)


@contextmanager
def translate():
    try:
        yield
    except service.ReturnNotFound as exc:
        raise HTTPException(404, detail=str(exc)) from exc
    except service.ReturnForbidden as exc:
        raise HTTPException(403, detail=str(exc)) from exc
    except (service.ReturnConflict, CalculationError) as exc:
        raise HTTPException(409, detail=str(exc)) from exc
    except Error as exc:
        if exc.errno == 1062:
            raise HTTPException(409, detail="Return already exists or conflicted; retrieve using original request ID") from exc
        if exc.errno in {1040, 1205, 1213, 2002, 2003, 2006, 2013, 2055}:
            raise HTTPException(503, detail="Database temporarily unavailable; resolve return request ID before retrying") from exc
        logger.error("Return database failure: %s", exc.errno)
        raise HTTPException(500, detail="Return recording failed; resolve request ID before retrying") from exc
    except (RuntimeError, ValidationError):
        logger.exception("Return recording failure")
        raise HTTPException(500, detail="Return recording failed; resolve request ID before retrying") from None


@router.get("/invoices/{invoice_id}/availability", response_model=ReturnAvailability)
def availability(invoice_id: ID, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.availability(conn, invoice_id)


@router.post("/quote", response_model=ReturnQuote)
def quote(cart: ReturnCart, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.quote_return(conn, cart)


@router.post("", response_model=ReturnDetail, status_code=201)
def create(request: CreateReturn, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.create_return(conn, user, request)


@router.get("", response_model=ReturnList)
def list_returns(params: Annotated[ReturnQuery, Query()], user: AdminUser, conn: DatabaseConnection):
    with translate(), service.snapshot(conn):
        return return_crud.list_returns(conn, params)


@router.get("/by-request/{request_id}", response_model=ReturnDetail)
def by_request(request_id: UUID, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.by_request(conn, request_id)


@router.get("/{return_id}", response_model=ReturnDetail)
def detail(return_id: ID, user: AdminUser, conn: DatabaseConnection):
    with translate():
        return service.get_return(conn, return_id)
